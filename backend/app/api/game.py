from collections.abc import Callable
from typing import Any, TypeVar
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.diff import diff_snapshots, extract_rolls
from app.core.map_generator import generate_layered_map_skeleton
from app.core.models import (
    Attributes,
    BASE_ATTR_VALUE,
    MapGenConfig,
    TOTAL_ALLOCATION_POINTS,
)
from app.core.rag import ingest_lore_document, retrieve_game_context
from app.core.world_loader import (
    WorldConflictError,
    WorldTemplate,
    compute_template_digest,
    delete_world_template,
    list_world_templates_with_diagnostics,
    load_world_template,
    patch_world_template,
    save_world_template,
    validate_world_id,
)
from app.database.store import ConcurrencyError
from app.runtime import build_character_profile_dict, service, store
from app.services.combat_log import build_minimal_combat_log, is_snapshot_in_combat
from app.services.scenario_service import validate_scenario_on_map

_T = TypeVar("_T")


def _run_service(fn: Callable[[], _T]) -> _T:
    """统一将领域校验异常与乐观锁冲突转换为标准 HTTP 状态码"""
    try:
        return fn()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConcurrencyError as e:
        raise HTTPException(status_code=409, detail=str(e))


router = APIRouter(prefix="/api/game", tags=["game"])


class CharacterProfilePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=24)
    bio: str = Field(default="", max_length=200)
    allocation: dict[str, int] = Field(..., description="6项属性自由分配点数（总和必须为60）")


class NewGameRequest(BaseModel):
    world_id: str = Field(default="dark_forest", description="世界观剧本ID")
    character_id: str | None = Field(default=None, description="可选：直接选用人物卡ID开局")
    player_name: str = Field(default="无名旅者", min_length=1, max_length=24)
    allocation: dict[str, int] | None = Field(
        default=None,
        description="6项属性自由分配点数（不传 character_id 时必填）",
    )
    use_random_map: bool = Field(
        default=True,
        description="是否按世界观与 map_config 动态生成分层地图（默认开启，节点与敌人由 LLM 渲染）",
    )
    map_config: MapGenConfig | None = Field(
        default=None,
        description="玩家自定义的地图生成参数（层数、每层节点数、节点权重、敌人强度）",
    )


class CharacterPreviewRequest(BaseModel):
    allocation: dict[str, int] = Field(default_factory=dict, description="6项属性分配点数")


# ==================== 游戏对局快照与开局 ====================


@router.get("/snapshot")
def get_snapshot():
    """获取 SQLite 权威世界快照（页面初始化与 F5 刷新直接调用）"""
    try:
        return service.get_snapshot()
    except RuntimeError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/new")
def start_new_game(req: NewGameRequest):
    """按选定剧本 + 人物卡（或自定义 60 点分配）开启新局"""
    try:
        player_name = req.player_name
        allocation = req.allocation
        starter_skill = None
        player_bio = ""
        if req.character_id:
            profile = store.get_character_profile(req.character_id)
            if profile is None:
                raise ValueError(f"人物卡不存在: {req.character_id}")
            player_name = profile["name"]
            allocation = profile["allocation"]
            starter_skill = profile.get("starter_skill")
            player_bio = profile.get("bio", "")
        snapshot = service.init_world(
            world_id=req.world_id,
            player_name=player_name,
            allocation=allocation,
            use_random_map=req.use_random_map,
            map_config=req.map_config,
            starter_skill=starter_skill,
            player_bio=player_bio,
        )
        return {"status": "started", "snapshot": snapshot}
    except WorldConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/reset")
def reset_game():
    """在当前剧本下快速重置一局（保留当前角色姓名与基础属性分配；原实例已删除则返回 409）"""
    cur_world = store.get_world()
    if cur_world is None:
        raise HTTPException(status_code=409, detail="当前没有可重置的活动对局，请先新建或选择世界")
    cur_meta = cur_world.get("meta") or {}
    world_id = str(cur_meta.get("world_id") or "")
    inst = store.get_world_instance(world_id) if world_id else None
    if inst is not None and inst.get("is_deleted"):
        raise HTTPException(
            status_code=409,
            detail=f"原世界模板「{world_id}」已从世界库移除，无法直接重开，请选择其他世界开始新局",
        )
    cur_player = store.get_entity("player_1")
    player_name = cur_player.name if cur_player else "无名旅者"
    allocation = None
    if cur_player is not None:
        raw_alloc = {
            k: max(0, v - BASE_ATTR_VALUE) for k, v in cur_player.attributes.model_dump().items()
        }
        if sum(raw_alloc.values()) == TOTAL_ALLOCATION_POINTS:
            allocation = raw_alloc
    starter_skill = cur_player.skills[0] if (cur_player and cur_player.skills) else None
    cur_map_config = cur_meta.get("map_config")
    use_random = bool(cur_meta.get("use_random_map", True))
    try:
        snapshot = service.init_world(
            world_id=world_id,
            player_name=player_name,
            allocation=allocation,
            use_random_map=use_random,
            map_config=cur_map_config if use_random else None,
            starter_skill=starter_skill,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"status": "reset", "snapshot": snapshot}


@router.get("/events")
def list_events(limit: int = 50):
    """查询历史确定性事件日志"""
    return {"events": store.list_events(limit=limit)}


@router.get("/history")
def list_narrative_history(limit: int = 200):
    """查询持久化剧情与对话历史（用于 F5 刷新完整恢复对话流）"""
    return {"history": store.list_narrative_logs(limit=limit)}


@router.get("/traces")
def list_agent_traces(limit: int = 30):
    """查询最近的 Agent 运行追踪记录（规划输入/输出、校验重试、降级原因、RAG 召回与耗时）"""
    return {"traces": store.list_agent_traces(limit=max(1, min(100, limit)))}


@router.get("/traces/{trace_id}")
def get_agent_trace_detail(trace_id: str):
    """查询单条 Agent 运行追踪详情"""
    trace = store.get_agent_trace(trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"未找到追踪记录: {trace_id}")
    return {"trace": trace}


@router.get("/rag/search")
def search_rag_knowledge(q: str, top_k: int = 4, scope: str = "player"):
    """调试/展示接口：针对当前世界观、世界书、NPC 资料与历史剧情执行 Hybrid RAG 检索并返回来源与得分"""
    valid_scope = "gm" if scope == "gm" else "player"
    hits = retrieve_game_context(
        store,
        query=q,
        top_k=max(1, min(10, top_k)),
        scope=valid_scope,
    )
    return {"query": q, "scope": valid_scope, "hits": hits}


class LoreDocumentCreate(BaseModel):
    doc_name: str = Field(..., min_length=1, max_length=80)
    content: str = Field(..., min_length=1, max_length=50000)
    visibility: str = Field(default="public", pattern="^(public|gm_only)$")


def _resolve_current_instance_id(world_id: str) -> str:
    inst = store.get_world_instance(world_id)
    if inst is not None and not inst.get("is_deleted"):
        return inst["instance_id"]
    try:
        tpl = load_world_template(world_id)
        synced = store.sync_world_instance(world_id, compute_template_digest(tpl))
        return synced["instance_id"]
    except Exception:
        return ""


@router.get("/worlds/{world_id}/lore")
def list_world_lore(world_id: str):
    """查询指定世界观当前实例下已入库的世界书/Lorebook 切片（不含原始向量字节）"""
    inst_id = _resolve_current_instance_id(world_id)
    chunks = store.list_knowledge_chunks(
        world_id, instance_id=inst_id if inst_id else None
    )
    return {
        "world_id": world_id,
        "instance_id": inst_id,
        "chunks": [
            {
                "chunk_id": c["chunk_id"],
                "doc_name": c["doc_name"],
                "title": c["title"],
                "content": c["content"],
                "visibility": c["visibility"],
                "embedding_model": c["embedding_model"],
                "embedding_dim": c["embedding_dim"],
                "updated_at": c["updated_at"],
            }
            for c in chunks
        ],
    }


@router.post("/worlds/{world_id}/lore")
def upsert_world_lore(world_id: str, req: LoreDocumentCreate):
    """导入/更新世界观设定文档：按实例隔离并递增版本，自动按 Markdown 切分、向量化并持久化"""
    inst_id = _resolve_current_instance_id(world_id)
    result = ingest_lore_document(
        store,
        world_id=world_id,
        doc_name=req.doc_name.strip(),
        content=req.content,
        visibility=req.visibility,
        instance_id=inst_id,
    )
    if inst_id:
        store.sync_world_instance(world_id, "", bump_revision=True)
    return result


@router.delete("/worlds/{world_id}/lore")
def delete_world_lore(world_id: str, doc_name: str | None = None):
    """删除指定世界观当前实例下的全部或单篇世界书切片"""
    inst_id = _resolve_current_instance_id(world_id)
    deleted = store.delete_knowledge_chunks(
        world_id=world_id,
        doc_name=doc_name,
        instance_id=inst_id if inst_id else None,
    )
    if deleted > 0 and inst_id:
        store.sync_world_instance(world_id, "", bump_revision=True)
    return {"world_id": world_id, "doc_name": doc_name, "deleted_count": deleted}


# ==================== 人物卡 CRUD ====================


@router.post("/characters/preview")
def preview_character_stats(req: CharacterPreviewRequest):
    """由后端统一计算并返回人物卡预览属性与生命/魔力上限，前端不独立计算"""
    return Attributes.preview_from_allocation(req.allocation)


@router.get("/characters")
def list_characters():
    return {"characters": store.list_character_profiles()}


@router.post("/characters")
def create_character(req: CharacterProfilePayload):
    def _create():
        profile_id = f"char_{uuid.uuid4().hex[:8]}"
        profile = build_character_profile_dict(
            profile_id, name=req.name, bio=req.bio, allocation=req.allocation
        )
        return {"character": store.save_character_profile(profile)}

    return _run_service(_create)


@router.put("/characters/{profile_id}")
def update_character(profile_id: str, req: CharacterProfilePayload):
    existing = store.get_character_profile(profile_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="人物卡不存在")

    def _update():
        profile = build_character_profile_dict(
            profile_id,
            name=req.name,
            bio=req.bio,
            allocation=req.allocation,
            existing_starter_skill=existing.get("starter_skill"),
        )
        return {"character": store.save_character_profile(profile)}

    return _run_service(_update)


@router.delete("/characters/{profile_id}")
def delete_character(profile_id: str):
    if not store.delete_character_profile(profile_id):
        raise HTTPException(status_code=404, detail="人物卡不存在")
    return {"status": "deleted", "profile_id": profile_id}


# ==================== 世界观剧本 CRUD ====================


@router.get("/worlds")
def get_worlds():
    """获取所有可用的外部世界观剧本插件列表与损坏文件诊断"""
    summaries, diagnostics = list_world_templates_with_diagnostics()
    enriched: list[dict[str, Any]] = []
    for item in summaries:
        inst = store.sync_world_instance(item["world_id"], item.get("content_digest", ""))
        enriched.append(
            {
                **item,
                "instance_id": inst["instance_id"],
                "revision": inst["revision"],
            }
        )
    return {"worlds": enriched, "diagnostics": diagnostics}


@router.post("/worlds/validate")
def validate_world_draft(raw_template: dict[str, Any]):
    """只读试跑校验：校验模板 Schema、地图连通性、规则锚点与可达路线/反例（不创建对局、不调用 LLM）。"""
    try:
        tpl = WorldTemplate.model_validate(raw_template)
    except Exception as e:
        return {
            "valid": False,
            "unverified": False,
            "errors": [{"path": "template", "message": str(e)}],
            "warnings": [],
            "routes": [],
            "counterexamples": [],
            "flag_sources": {},
        }

    if tpl.scenario is None:
        return {
            "valid": True,
            "unverified": False,
            "errors": [],
            "warnings": ["未配置自定义规则，将使用默认通关条件（清空终局首领节点）。"],
            "routes": [
                {
                    "ending_id": "default_boss_clear",
                    "ending_label": "清空终局首领节点",
                    "trigger": "boss_cleared",
                    "steps": ["move:boss_node", "clear_boss"],
                }
            ],
            "counterexamples": [],
            "flag_sources": {},
        }

    if tpl.nodes:
        nodes, _, start_id = service._build_map_from_template(
            tpl.nodes, tpl.enemies, tpl.start_node_id or tpl.nodes[0].node_id
        )
        is_dynamic = False
    else:
        nodes, _, start_id = generate_layered_map_skeleton(
            preset_enemies=tpl.enemies,
            map_config=tpl.map_config,
        )
        is_dynamic = True

    return validate_scenario_on_map(
        tpl.scenario,
        nodes,
        start_id,
        is_dynamic_map=is_dynamic,
    )


@router.get("/worlds/{world_id}")
def get_world_detail(world_id: str):
    """获取单个世界观剧本的完整 JSON 数据与当前版本（用于编辑与导出）"""
    try:
        validate_world_id(world_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        tpl = load_world_template(world_id)
        digest = compute_template_digest(tpl)
        inst = store.sync_world_instance(tpl.world_id, digest)
        return {
            "world": tpl.model_dump(mode="json"),
            "instance_id": inst["instance_id"],
            "revision": inst["revision"],
            "content_digest": digest,
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/worlds/upload")
def upload_world_template(raw_template: dict[str, Any], replace: bool = False):
    """新建或显式替换世界观剧本 JSON（默认仅新建，ID 冲突返回 409）。"""
    try:
        tpl = save_world_template(raw_template, create_only=not replace)
        digest = compute_template_digest(tpl)
        inst = store.sync_world_instance(tpl.world_id, digest, create_new=False)
        return {
            "status": "replaced" if replace else "loaded",
            "world": {
                "world_id": tpl.world_id,
                "title": tpl.title,
                "genre": tpl.genre,
                "goal": tpl.goal,
                "node_count": len(tpl.nodes),
                "enemy_count": len(tpl.enemies),
                "has_scenario": tpl.scenario is not None,
                "has_static_map": bool(tpl.nodes),
                "map_config": tpl.map_config.model_dump(mode="json"),
                "instance_id": inst["instance_id"],
                "revision": inst["revision"],
                "content_digest": digest,
            },
        }
    except WorldConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"剧本校验失败: {e}")


@router.patch("/worlds/{world_id}")
def patch_world_endpoint(world_id: str, raw_patch: dict[str, Any]):
    """局部更新世界观剧本：保留未提交字段（如 nodes / enemies / scenario），支持 expected_revision 并发校验。"""
    payload = dict(raw_patch)
    expected_rev = payload.pop("expected_revision", None)
    if expected_rev is not None:
        cur_inst = store.get_world_instance(world_id)
        if cur_inst is not None and not cur_inst.get("is_deleted"):
            if int(expected_rev) != int(cur_inst["revision"]):
                raise HTTPException(
                    status_code=409,
                    detail=f"剧本版本冲突（期望 revision={expected_rev}，当前 {cur_inst['revision']}），请刷新后重试",
                )
    try:
        tpl = patch_world_template(world_id, payload)
        digest = compute_template_digest(tpl)
        inst = store.sync_world_instance(world_id, digest)
        return {
            "status": "updated",
            "world": tpl.model_dump(mode="json"),
            "instance_id": inst["instance_id"],
            "revision": inst["revision"],
            "content_digest": digest,
        }
    except WorldConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"剧本校验失败: {e}")


@router.put("/worlds/{world_id}")
def update_world_template(world_id: str, raw_template: dict[str, Any]):
    """整份替换指定的世界观剧本 JSON（支持 expected_revision 并发校验）"""
    payload = dict(raw_template)
    expected_rev = payload.pop("expected_revision", None)
    if expected_rev is not None:
        cur_inst = store.get_world_instance(world_id)
        if cur_inst is not None and not cur_inst.get("is_deleted"):
            if int(expected_rev) != int(cur_inst["revision"]):
                raise HTTPException(
                    status_code=409,
                    detail=f"剧本版本冲突（期望 revision={expected_rev}，当前 {cur_inst['revision']}），请刷新后重试",
                )
    payload["world_id"] = world_id
    try:
        tpl = save_world_template(payload, create_only=False)
        digest = compute_template_digest(tpl)
        inst = store.sync_world_instance(world_id, digest)
        return {
            "status": "updated",
            "world": tpl.model_dump(mode="json"),
            "instance_id": inst["instance_id"],
            "revision": inst["revision"],
            "content_digest": digest,
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"剧本校验失败: {e}")


@router.delete("/worlds/{world_id}")
def remove_world_template(world_id: str):
    """删除指定的世界观剧本插件（不级联删除进行中对局冻结的资料）"""
    try:
        deleted = delete_world_template(world_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not deleted:
        raise HTTPException(status_code=404, detail=f"未找到剧本: {world_id}")
    store.mark_world_instance_deleted(world_id)
    cur_world = store.get_world() or {}
    is_active = (cur_world.get("meta") or {}).get("world_id") == world_id
    return {
        "status": "deleted",
        "world_id": world_id,
        "active_run_affected": is_active,
        "active_run_can_continue": is_active,
        "can_restart": False,
    }


# ==================== 物品栏 & 战利品拾取 ====================


class GridPlaceRequest(BaseModel):
    item_id: str
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    rotated: bool = False
    rotation: int | None = Field(default=None, ge=0, le=3)


class UseItemRequest(BaseModel):
    item_id: str = Field(..., min_length=1, description="要使用的背包道具 ID 或名称")


class CastSkillRequest(BaseModel):
    skill_id: str = Field(..., min_length=1, description="技能 ID 或中文名称")
    target_id: str | None = Field(default=None, description="可选目标敌人 entity_id")


class CombatAttackRequest(BaseModel):
    target_id: str = Field(..., min_length=1, description="目标敌人 entity_id")
    attr_name: str = Field(default="strength", description="攻击属性：strength / dexterity / intelligence")


class EventChoiceRequest(BaseModel):
    choice_id: str = Field(..., min_length=1, description="事件方案 ID")


class ScenarioChoiceRequest(BaseModel):
    run_id: str = Field(..., min_length=1, description="当前对局 ID")
    expected_version: int = Field(..., ge=0, description="预期状态版本号（防重放与并发冲突）")
    event_id: str = Field(..., min_length=1, description="事件 ID，终点主动结局使用 $ending")
    choice_id: str = Field(..., min_length=1, description="选项 ID")


class TownActionRequest(BaseModel):
    action_type: str = Field(
        ...,
        min_length=1,
        description="营火/城镇整备操作：camp_rest / resupply / calm_mind / upgrade_skill / leave_town",
    )
    skill_id: str | None = Field(default=None, description="upgrade_skill 时指定要强化的技能 ID")


class ShopBuyRequest(BaseModel):
    offer_id: str = Field(..., min_length=1, description="行商商品 ID")


class TreasurePickRequest(BaseModel):
    item_id: str | None = Field(default=None, description="要拾取的遗物 ID（留空则放弃折换金币补给）")


class SkillRewardPickRequest(BaseModel):
    skill_id: str | None = Field(default=None, description="3选1技能ID（留空则跳过换取补给与减压）")
    replace_skill_id: str | None = Field(default=None, description="满4个技能时指定要替换的旧技能ID")


class MoveNodeRequest(BaseModel):
    target_node_id: str = Field(..., min_length=1, description="要移动前往的相邻节点 ID")


@router.post("/move")
def move_to_node(req: MoveNodeRequest):
    """确定性移动至指定相邻节点（供地图点击直连，不依赖 LLM 规划器）"""

    def _op() -> dict[str, Any]:
        before_snap = service.get_snapshot()
        result = service.move_to(target_node_id=req.target_node_id)
        after_snap = service.get_snapshot()
        rolls = extract_rolls(result)
        state_changes = diff_snapshots(before_snap, after_snap)
        node = after_snap.get("current_node") or {}
        evt = node.get("active_event") or {}
        if evt and not node.get("event_resolved"):
            intro = f"{node.get('description', '')}\n\n【{evt.get('title', '区域事件')}】{evt.get('description', '')}".strip()
        else:
            intro = str(node.get("description") or f"已抵达【{node.get('node_name', req.target_node_id)}】。")
        move_log = store.append_narrative_log(
            "dm",
            intro,
            rolls=rolls,
            state_changes=state_changes,
        )
        return {
            "result": result,
            "rolls": rolls,
            "state_changes": state_changes,
            "move_log": move_log,
            "snapshot": after_snap,
        }

    return _run_service(_op)


def _execute_logged_action(
    action_fn: Callable[[], dict[str, Any]],
    *,
    log_key: str,
    log_role: str,
    summary_fn: Callable[[dict[str, Any]], str],
    include_rolls: bool = True,
    persist_rolls_in_log: bool = False,
    persist_changes_in_log: bool = False,
) -> dict[str, Any]:
    """统一执行「快照前 → 领域动作 → 快照后 → Diff/Rolls → 写入剧情日志」管线"""

    def _op() -> dict[str, Any]:
        before_snap = service.get_snapshot()
        result = action_fn()
        after_snap = service.get_snapshot()
        rolls = extract_rolls(result) if include_rolls else []
        state_changes = diff_snapshots(before_snap, after_snap)
        log_entry = store.append_narrative_log(
            log_role,
            summary_fn(result),
            rolls=rolls if persist_rolls_in_log else None,
            state_changes=state_changes if persist_changes_in_log else None,
        )
        return {
            "result": result,
            "rolls": rolls,
            "state_changes": state_changes,
            log_key: log_entry,
            "snapshot": after_snap,
        }

    return _run_service(_op)


@router.post("/combat/attack")
def combat_attack(req: CombatAttackRequest):
    """独立战斗界面直接发动确定性攻击，返回完整判定明细并向对话框写入最简记录"""
    return _execute_logged_action(
        lambda: service.attack(
            attacker_id="player_1",
            defender_id=req.target_id,
            attr_name=req.attr_name,
        ),
        log_key="combat_log",
        log_role="combat",
        summary_fn=lambda res: build_minimal_combat_log("attack", res),
        persist_rolls_in_log=True,
    )


@router.post("/combat/defend")
def combat_defend():
    """防守架势：本回合受击减半、恢复 +8 MP、压力 -5，并执行敌人明牌意图"""
    return _execute_logged_action(
        lambda: service.defend(player_id="player_1"),
        log_key="combat_log",
        log_role="combat",
        summary_fn=lambda res: build_minimal_combat_log("defend", res),
        persist_rolls_in_log=True,
    )


@router.post("/shop/buy")
def buy_shop_offer(req: ShopBuyRequest):
    """在行商补给站购买商品"""
    return _execute_logged_action(
        lambda: service.buy_shop_offer(offer_id=req.offer_id),
        log_key="shop_log",
        log_role="system",
        summary_fn=lambda res: str(res.get("summary") or "完成交易"),
        include_rolls=False,
        persist_changes_in_log=True,
    )


@router.post("/shop/leave")
def leave_shop():
    """离开行商摊位"""
    return _execute_logged_action(
        lambda: service.leave_shop(),
        log_key="shop_log",
        log_role="system",
        summary_fn=lambda res: str(res.get("summary") or "离开行商"),
        include_rolls=False,
    )


@router.post("/treasure/pick")
def pick_treasure(req: TreasurePickRequest):
    """从遗物宝箱 3 选 1 拾取遗物或放弃折换金币补给"""
    return _execute_logged_action(
        lambda: service.pick_treasure(item_id=req.item_id),
        log_key="treasure_log",
        log_role="system",
        summary_fn=lambda res: str(res.get("summary") or "开启遗物宝箱"),
        include_rolls=False,
        persist_changes_in_log=True,
    )


@router.post("/skills/reward/pick")
def pick_skill_reward(req: SkillRewardPickRequest):
    """从战斗后的技能 3 选 1 中挑选习得或跳过换取补给与减压"""
    return _run_service(
        lambda: service.pick_skill_reward(
            skill_id=req.skill_id,
            replace_skill_id=req.replace_skill_id,
        )
    )


@router.post("/scenario/choice")
def resolve_scenario_choice_endpoint(req: ScenarioChoiceRequest):
    """执行 V0.2 声明式剧情选择或终局选择 ($ending)，校验 run_id 与 expected_version。"""
    return _execute_logged_action(
        lambda: service.resolve_scenario_choice(
            event_id=req.event_id,
            choice_id=req.choice_id,
            run_id=req.run_id,
            expected_version=req.expected_version,
        ),
        log_key="scenario_log",
        log_role="dm",
        summary_fn=lambda res: str(res.get("summary") or f"处理剧情事件 {req.event_id}"),
        include_rolls=False,
        persist_changes_in_log=True,
    )


@router.post("/event/choice")
def resolve_event_choice(req: EventChoiceRequest):
    """执行事件节点的结构化方案，返回掷骰明细、状态变化与最新快照"""
    return _execute_logged_action(
        lambda: service.resolve_event_choice(choice_id=req.choice_id),
        log_key="event_log",
        log_role="dm",
        summary_fn=lambda res: str(res.get("summary") or f"执行方案 {req.choice_id}"),
        persist_rolls_in_log=True,
        persist_changes_in_log=True,
    )


@router.post("/town/action")
def perform_town_action(req: TownActionRequest):
    """执行营火/城镇有限整备操作（休整 / 补给 / 减压 / 磨砺战技 / 结束整备）"""
    return _execute_logged_action(
        lambda: service.town_action(action_type=req.action_type, skill_id=req.skill_id),
        log_key="town_log",
        log_role="system",
        summary_fn=lambda res: str(res.get("summary") or "完成城镇整备"),
        include_rolls=False,
        persist_changes_in_log=True,
    )


@router.post("/skill")
def cast_player_skill(req: CastSkillRequest):
    """释放角色已习得的 MP 技能，返回判定明细并记录最简日志"""

    def _op():
        before_snap = service.get_snapshot()
        in_combat = is_snapshot_in_combat(before_snap)
        result = service.cast_skill(skill_ref=req.skill_id, target_id=req.target_id)
        after_snap = service.get_snapshot()
        rolls = extract_rolls(result)
        state_changes = diff_snapshots(before_snap, after_snap)
        summary = build_minimal_combat_log("cast_skill", result)
        combat_log = store.append_narrative_log(
            "combat" if in_combat else "system",
            summary,
            rolls=rolls,
            state_changes=state_changes if not in_combat else None,
        )
        return {
            "result": result,
            "rolls": rolls,
            "state_changes": state_changes,
            "combat_log": combat_log,
            "snapshot": after_snap,
        }

    return _run_service(_op)


class LearnSkillRequest(BaseModel):
    skill_id: str = Field(..., min_length=1, description="待领悟的技能 ID")
    replace_skill_id: str | None = Field(
        default=None, description="技能栏满 4 个时指定要替换的旧技能 ID"
    )


@router.post("/skills/learn")
def learn_pending_skill(req: LearnSkillRequest):
    """习得待领悟的新技能（满 4 个时替换指定旧技能）"""
    return _run_service(
        lambda: {
            "snapshot": service.learn_pending_skill(
                skill_id=req.skill_id,
                replace_skill_id=req.replace_skill_id,
            )
        }
    )


@router.delete("/skills/pending/{skill_id}")
def discard_pending_skill(skill_id: str):
    """放弃单个待领悟技能"""
    return _run_service(lambda: {"snapshot": service.discard_pending_skill(skill_id=skill_id)})


@router.post("/inventory/use")
def use_item_from_inventory(req: UseItemRequest):
    """主动使用背包中的消耗品或钥匙道具"""

    def _op():
        before_snap = service.get_snapshot()
        in_combat = is_snapshot_in_combat(before_snap)
        result = service.use_item(item_ref=req.item_id)
        after_snap = service.get_snapshot()
        rolls = extract_rolls(result)
        state_changes = diff_snapshots(before_snap, after_snap)
        combat_log = None
        if in_combat:
            summary = build_minimal_combat_log("use_item", result)
            combat_log = store.append_narrative_log("combat", summary, rolls=rolls)
        return {
            "result": result,
            "rolls": rolls,
            "state_changes": state_changes,
            "combat_log": combat_log,
            "snapshot": after_snap,
        }

    return _run_service(_op)


@router.post("/inventory/loot/place")
def place_loot_into_inventory(req: GridPlaceRequest):
    """从战利品弹窗拖拽道具放入物品栏格子"""
    return _run_service(
        lambda: {
            "snapshot": service.loot_place_item(
                item_id=req.item_id,
                x=req.x,
                y=req.y,
                rotated=req.rotated,
                rotation=req.rotation,
            )
        }
    )


@router.post("/inventory/move")
def move_item_in_inventory(req: GridPlaceRequest):
    """在物品栏格子内拖拽移动或旋转物品"""
    return _run_service(
        lambda: {
            "snapshot": service.move_inventory_item(
                item_id=req.item_id,
                x=req.x,
                y=req.y,
                rotated=req.rotated,
                rotation=req.rotation,
            )
        }
    )


@router.post("/inventory/sort")
def sort_player_inventory():
    """一键整理背包：占格数降序 first-fit 自动装箱"""
    return _run_service(lambda: {"snapshot": service.sort_inventory()})


@router.delete("/inventory/items/{item_id}")
def delete_item_from_inventory(item_id: str):
    """删除/丢弃物品栏中的物品"""
    return _run_service(lambda: {"snapshot": service.delete_inventory_item(item_id=item_id)})


@router.delete("/inventory/loot/{item_id}")
def discard_single_loot(item_id: str):
    """丢弃单件待拾取战利品"""
    return _run_service(lambda: {"snapshot": service.discard_pending_loot(item_id=item_id)})


@router.post("/inventory/loot/clear")
def clear_all_pending_loot():
    """放弃剩余全部待拾取战利品"""
    return _run_service(lambda: {"snapshot": service.discard_pending_loot(item_id=None)})


@router.get("/items/catalog")
def list_generated_items(world_id: str | None = None):
    """查看由 LLM 动态生成并持久化在数据库中的道具图鉴"""
    return {"items": store.list_catalog_items(world_id=world_id)}
