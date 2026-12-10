from typing import Any
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.agent.graph import service, store
from app.core.models import Attributes, MapGenConfig, calculate_derived_vitals
from app.core.rag import retrieve_game_context
from app.core.world_loader import (
    delete_world_template,
    list_world_templates,
    load_world_template,
    save_world_template,
    validate_world_id,
)
from app.database.store import ConcurrencyError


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


def _build_profile_dict(
    profile_id: str,
    req: CharacterProfilePayload,
    existing_starter_skill: dict[str, Any] | None = None,
) -> dict[str, Any]:
    attrs = Attributes.from_player_allocation(**req.allocation)
    max_hp, max_mp = calculate_derived_vitals(attrs)
    attr_dict = attrs.model_dump()
    top_attr = max(attr_dict, key=lambda k: attr_dict[k])
    starter_skill = existing_starter_skill
    if starter_skill is None:
        skill_obj = service._safe_generate_skill(
            context=f"角色「{req.name.strip()}」的初始招牌技能。人物简介：{req.bio.strip() or '无'}",
            preferred_attr=top_attr,
        )
        starter_skill = skill_obj.model_dump(mode="json")
    return {
        "profile_id": profile_id,
        "name": req.name.strip(),
        "bio": req.bio.strip(),
        "allocation": {k: int(req.allocation.get(k, 0)) for k in Attributes.model_fields},
        "attributes": attr_dict,
        "max_hp": max_hp,
        "max_mp": max_mp,
        "starter_skill": starter_skill,
    }


# ==================== 游戏对局快照与开局 ====================


@router.get("/snapshot")
def get_snapshot():
    """获取 SQLite 权威世界快照（页面初始化与 F5 刷新直接调用）"""
    return service.get_snapshot()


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
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/reset")
def reset_game():
    """在当前剧本下快速重置一局（保留当前角色姓名与基础属性分配）"""
    cur_world = store.get_world() or {}
    world_id = (cur_world.get("meta") or {}).get("world_id", "dark_forest")
    cur_player = store.get_entity("player_1")
    player_name = cur_player.name if cur_player else "无名旅者"
    allocation = None
    if cur_player is not None:
        raw_alloc = {k: max(0, v - 30) for k, v in cur_player.attributes.model_dump().items()}
        if sum(raw_alloc.values()) == 60:
            allocation = raw_alloc
    starter_skill = cur_player.skills[0] if (cur_player and cur_player.skills) else None
    cur_map_config = (cur_world.get("meta") or {}).get("map_config")
    snapshot = service.init_world(
        world_id=world_id,
        player_name=player_name,
        allocation=allocation,
        use_random_map=True,
        map_config=cur_map_config,
        starter_skill=starter_skill,
    )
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
def search_rag_knowledge(q: str, top_k: int = 4):
    """调试/展示接口：针对当前世界观、NPC 资料与历史剧情执行 RAG 检索并返回来源与得分"""
    hits = retrieve_game_context(store, query=q, top_k=max(1, min(10, top_k)))
    return {"query": q, "hits": hits}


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
    try:
        profile_id = f"char_{uuid.uuid4().hex[:8]}"
        profile = _build_profile_dict(profile_id, req)
        return {"character": store.save_character_profile(profile)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/characters/{profile_id}")
def update_character(profile_id: str, req: CharacterProfilePayload):
    existing = store.get_character_profile(profile_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="人物卡不存在")
    try:
        profile = _build_profile_dict(
            profile_id,
            req,
            existing_starter_skill=existing.get("starter_skill"),
        )
        return {"character": store.save_character_profile(profile)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/characters/{profile_id}")
def delete_character(profile_id: str):
    if not store.delete_character_profile(profile_id):
        raise HTTPException(status_code=404, detail="人物卡不存在")
    return {"status": "deleted", "profile_id": profile_id}


# ==================== 世界观剧本 CRUD ====================


@router.get("/worlds")
def get_worlds():
    """获取所有可用的外部世界观剧本插件列表"""
    return {"worlds": list_world_templates()}


@router.get("/worlds/{world_id}")
def get_world_detail(world_id: str):
    """获取单个世界观剧本的完整 JSON 数据（用于主界面编辑）"""
    try:
        validate_world_id(world_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        tpl = load_world_template(world_id)
        return {"world": tpl.model_dump(mode="json")}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/worlds/upload")
def upload_world_template(raw_template: dict[str, Any]):
    """新建或热加载持久化一个世界观剧本 JSON（带 Schema 与 BFS 连通性校验）"""
    try:
        tpl = save_world_template(raw_template)
        return {
            "status": "loaded",
            "world": {
                "world_id": tpl.world_id,
                "title": tpl.title,
                "genre": tpl.genre,
                "goal": tpl.goal,
                "node_count": len(tpl.nodes),
                "enemy_count": len(tpl.enemies),
                "map_config": tpl.map_config.model_dump(mode="json"),
            },
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"剧本校验失败: {e}")


@router.put("/worlds/{world_id}")
def update_world_template(world_id: str, raw_template: dict[str, Any]):
    """编辑并覆盖指定的世界观剧本 JSON"""
    raw_template["world_id"] = world_id
    try:
        tpl = save_world_template(raw_template)
        return {"status": "updated", "world": tpl.model_dump(mode="json")}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"剧本校验失败: {e}")


@router.delete("/worlds/{world_id}")
def remove_world_template(world_id: str):
    """删除指定的世界观剧本插件"""
    try:
        deleted = delete_world_template(world_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not deleted:
        raise HTTPException(status_code=404, detail=f"未找到剧本: {world_id}")
    return {"status": "deleted", "world_id": world_id}


# ==================== 物品栏 & 战利品拾取 ====================


class GridPlaceRequest(BaseModel):
    item_id: str
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    rotated: bool = False


class UseItemRequest(BaseModel):
    item_id: str = Field(..., min_length=1, description="要使用的背包道具 ID 或名称")


class CastSkillRequest(BaseModel):
    skill_id: str = Field(..., min_length=1, description="技能 ID 或中文名称")
    target_id: str | None = Field(default=None, description="可选目标敌人 entity_id")


@router.post("/skill")
def cast_player_skill(req: CastSkillRequest):
    """释放角色已习得的 MP 技能"""
    try:
        result = service.cast_skill(skill_ref=req.skill_id, target_id=req.target_id)
        return {"result": result, "snapshot": service.get_snapshot()}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConcurrencyError as e:
        raise HTTPException(status_code=409, detail=str(e))


class LearnSkillRequest(BaseModel):
    skill_id: str = Field(..., min_length=1, description="待领悟的技能 ID")
    replace_skill_id: str | None = Field(
        default=None, description="技能栏满 4 个时指定要替换的旧技能 ID"
    )


@router.post("/skills/learn")
def learn_pending_skill(req: LearnSkillRequest):
    """习得待领悟的新技能（满 4 个时替换指定旧技能）"""
    try:
        snapshot = service.learn_pending_skill(
            skill_id=req.skill_id,
            replace_skill_id=req.replace_skill_id,
        )
        return {"snapshot": snapshot}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConcurrencyError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.delete("/skills/pending/{skill_id}")
def discard_pending_skill(skill_id: str):
    """放弃单个待领悟技能"""
    try:
        return {"snapshot": service.discard_pending_skill(skill_id=skill_id)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConcurrencyError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/inventory/use")
def use_item_from_inventory(req: UseItemRequest):
    """主动使用背包中的消耗品或钥匙道具"""
    try:
        result = service.use_item(item_ref=req.item_id)
        return {"result": result, "snapshot": service.get_snapshot()}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConcurrencyError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/inventory/loot/place")
def place_loot_into_inventory(req: GridPlaceRequest):
    """从战利品弹窗拖拽道具放入物品栏格子"""
    try:
        snapshot = service.loot_place_item(
            item_id=req.item_id, x=req.x, y=req.y, rotated=req.rotated
        )
        return {"snapshot": snapshot}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConcurrencyError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/inventory/move")
def move_item_in_inventory(req: GridPlaceRequest):
    """在物品栏格子内拖拽移动或旋转物品"""
    try:
        snapshot = service.move_inventory_item(
            item_id=req.item_id, x=req.x, y=req.y, rotated=req.rotated
        )
        return {"snapshot": snapshot}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConcurrencyError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.delete("/inventory/items/{item_id}")
def delete_item_from_inventory(item_id: str):
    """删除/丢弃物品栏中的物品"""
    try:
        snapshot = service.delete_inventory_item(item_id=item_id)
        return {"snapshot": snapshot}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConcurrencyError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.delete("/inventory/loot/{item_id}")
def discard_single_loot(item_id: str):
    """丢弃单件待拾取战利品"""
    try:
        return {"snapshot": service.discard_pending_loot(item_id=item_id)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConcurrencyError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/inventory/loot/clear")
def clear_all_pending_loot():
    """放弃剩余全部待拾取战利品"""
    try:
        return {"snapshot": service.discard_pending_loot(item_id=None)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConcurrencyError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.get("/items/catalog")
def list_generated_items(world_id: str | None = None):
    """查看由 LLM 动态生成并持久化在数据库中的道具图鉴"""
    return {"items": store.list_catalog_items(world_id=world_id)}
