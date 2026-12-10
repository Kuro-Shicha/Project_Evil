from typing import Any
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.agent.simple_graph import service, store
from app.core.models import Attributes
from app.core.world_loader import (
    delete_world_template,
    list_world_templates,
    load_world_template,
    save_world_template,
)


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


def _build_profile_dict(profile_id: str, req: CharacterProfilePayload) -> dict[str, Any]:
    attrs = Attributes.from_player_allocation(**req.allocation)
    return {
        "profile_id": profile_id,
        "name": req.name.strip(),
        "bio": req.bio.strip(),
        "allocation": {k: int(req.allocation.get(k, 0)) for k in Attributes.model_fields},
        "attributes": attrs.model_dump(),
        "max_hp": 60 + attrs.tolerance,
        "max_mp": 20 + attrs.intelligence // 2,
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
        if req.character_id:
            profile = store.get_character_profile(req.character_id)
            if profile is None:
                raise ValueError(f"人物卡不存在: {req.character_id}")
            player_name = profile["name"]
            allocation = profile["allocation"]
        snapshot = service.init_world(
            world_id=req.world_id,
            player_name=player_name,
            allocation=allocation,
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
    snapshot = service.init_world(
        world_id=world_id,
        player_name=player_name,
        allocation=allocation,
    )
    return {"status": "reset", "snapshot": snapshot}


@router.get("/events")
def list_events(limit: int = 50):
    """查询历史确定性事件日志"""
    return {"events": store.list_events(limit=limit)}


# ==================== 人物卡 CRUD ====================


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
    if store.get_character_profile(profile_id) is None:
        raise HTTPException(status_code=404, detail="人物卡不存在")
    try:
        profile = _build_profile_dict(profile_id, req)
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
    if not delete_world_template(world_id):
        raise HTTPException(status_code=404, detail=f"未找到剧本: {world_id}")
    return {"status": "deleted", "world_id": world_id}


# ==================== 物品栏 & 战利品拾取 ====================


class GridPlaceRequest(BaseModel):
    item_id: str
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    rotated: bool = False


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


@router.delete("/inventory/items/{item_id}")
def delete_item_from_inventory(item_id: str):
    """删除/丢弃物品栏中的物品"""
    try:
        snapshot = service.delete_inventory_item(item_id=item_id)
        return {"snapshot": snapshot}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/inventory/loot/{item_id}")
def discard_single_loot(item_id: str):
    """丢弃单件待拾取战利品"""
    return {"snapshot": service.discard_pending_loot(item_id=item_id)}


@router.post("/inventory/loot/clear")
def clear_all_pending_loot():
    """放弃剩余全部待拾取战利品"""
    return {"snapshot": service.discard_pending_loot(item_id=None)}


@router.get("/items/catalog")
def list_generated_items(world_id: str | None = None):
    """查看由 LLM 动态生成并持久化在数据库中的道具图鉴"""
    return {"items": store.list_catalog_items(world_id=world_id)}


# ==================== 塔科夫式物品栏 & 战利品拾取 ====================


class GridPlaceRequest(BaseModel):
    item_id: str
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    rotated: bool = False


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


@router.delete("/inventory/items/{item_id}")
def delete_item_from_inventory(item_id: str):
    """删除/丢弃物品栏中的物品"""
    try:
        snapshot = service.delete_inventory_item(item_id=item_id)
        return {"snapshot": snapshot}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/inventory/loot/{item_id}")
def discard_single_loot(item_id: str):
    """丢弃单件待拾取战利品"""
    return {"snapshot": service.discard_pending_loot(item_id=item_id)}


@router.post("/inventory/loot/clear")
def clear_all_pending_loot():
    """放弃剩余全部待拾取战利品"""
    return {"snapshot": service.discard_pending_loot(item_id=None)}


@router.get("/items/catalog")
def list_generated_items(world_id: str | None = None):
    """查看由 LLM 动态生成并持久化在数据库中的道具图鉴"""
    return {"items": store.list_catalog_items(world_id=world_id)}
