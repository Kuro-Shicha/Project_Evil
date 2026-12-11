from collections import deque
import json
from pathlib import Path
import re

from pydantic import BaseModel, Field, field_validator

from app.core.models import Entity, MapGenConfig, MapNode


WORLDS_DIR = Path(__file__).resolve().parents[2] / "data" / "worlds"
WORLD_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def validate_world_id(world_id: str) -> str:
    """严格校验 world_id，防止路径穿越攻击"""
    if not isinstance(world_id, str) or not WORLD_ID_PATTERN.fullmatch(world_id):
        raise ValueError(
            "world_id 仅允许 1~64 位字母、数字、下划线或连字符，禁止包含路径分隔符或特殊字符"
        )
    return world_id


class WorldTemplate(BaseModel):
    """外部可注入的世界观剧本插件 Schema（节点与敌人可选，默认由系统按世界观与 map_config 动态生成）"""

    world_id: str = Field(..., description="剧本唯一标识")
    title: str = Field(..., description="剧本标题")
    genre: str = Field(..., description="题材风格，如 暗黑奇幻 / 赛博朋克")
    background_prompt: str = Field(..., description="注入给 DM 的世界观背景提示词")
    goal: str = Field(..., description="本局游戏目标")
    map_config: MapGenConfig = Field(
        default_factory=MapGenConfig, description="默认地图生成参数（层数、每层节点数、节点权重、敌人强度）"
    )
    start_node_id: str | None = Field(default=None, description="可选：静态预设起点节点ID")
    nodes: list[MapNode] = Field(default_factory=list, description="可选：静态预设地图节点列表")
    enemies: list[Entity] = Field(default_factory=list, description="可选：剧本预设敌人列表")

    @field_validator("world_id")
    @classmethod
    def _check_world_id(cls, value: str) -> str:
        return validate_world_id(value)


def validate_world_connectivity(template: WorldTemplate) -> None:
    """BFS 校验静态预设地图连通性；若剧本采用动态生成（nodes 为空）则直接通过"""
    if not template.nodes:
        return
    node_map = {n.node_id: n for n in template.nodes}
    start_id = template.start_node_id or template.nodes[0].node_id
    if start_id not in node_map:
        raise ValueError(f"起点节点 {start_id} 不存在于 nodes 中")

    visited: set[str] = set()
    queue: deque[str] = deque([start_id])
    while queue:
        cur = queue.popleft()
        if cur in visited:
            continue
        visited.add(cur)
        for nb in node_map[cur].neighbor_nodes:
            if nb not in node_map:
                raise ValueError(f"节点 {cur} 引用了不存在的相邻节点 {nb}")
            if nb not in visited:
                queue.append(nb)

    unreachable = set(node_map.keys()) - visited
    if unreachable:
        raise ValueError(f"地图存在无法从起点到达的孤岛节点: {sorted(unreachable)}")


def list_world_templates(worlds_dir: Path = WORLDS_DIR) -> list[dict]:
    """扫描所有可用的 JSON 剧本插件"""
    worlds_dir.mkdir(parents=True, exist_ok=True)
    summaries: list[dict] = []
    for path in sorted(worlds_dir.glob("*.json")):
        try:
            tpl = load_world_template_from_file(path)
            summaries.append(
                {
                    "world_id": tpl.world_id,
                    "title": tpl.title,
                    "genre": tpl.genre,
                    "goal": tpl.goal,
                    "node_count": len(tpl.nodes),
                    "enemy_count": len(tpl.enemies),
                    "map_config": tpl.map_config.model_dump(mode="json"),
                }
            )
        except Exception:
            continue
    return summaries


def load_world_template_from_file(path: Path) -> WorldTemplate:
    raw = json.loads(path.read_text(encoding="utf-8"))
    tpl = WorldTemplate.model_validate(raw)
    validate_world_connectivity(tpl)
    return tpl


def load_world_template(world_id: str, worlds_dir: Path = WORLDS_DIR) -> WorldTemplate:
    validate_world_id(world_id)
    for path in worlds_dir.glob("*.json"):
        try:
            tpl = load_world_template_from_file(path)
        except Exception:
            continue
        if tpl.world_id == world_id:
            return tpl
    raise ValueError(f"未找到世界观剧本插件: {world_id}")


def save_world_template(raw_data: dict, worlds_dir: Path = WORLDS_DIR) -> WorldTemplate:
    """校验并热加载持久化一个新的外部剧本 JSON"""
    tpl = WorldTemplate.model_validate(raw_data)
    validate_world_id(tpl.world_id)
    validate_world_connectivity(tpl)
    base_dir = worlds_dir.resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    target = (base_dir / f"{tpl.world_id}.json").resolve()
    if target.parent != base_dir:
        raise ValueError("非法剧本路径：禁止写入剧本目录之外的位置")
    target.write_text(
        json.dumps(tpl.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return tpl


def delete_world_template(world_id: str, worlds_dir: Path = WORLDS_DIR) -> bool:
    """删除指定的世界观剧本 JSON 文件"""
    validate_world_id(world_id)
    for path in worlds_dir.glob("*.json"):
        try:
            tpl = load_world_template_from_file(path)
            if tpl.world_id == world_id:
                path.unlink()
                return True
        except Exception:
            continue
    return False
