from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.core.models import Entity, MapGenConfig, MapNode
from app.core.scenario_models import ScenarioConfig


WORLDS_DIR = Path(__file__).resolve().parents[2] / "data" / "worlds"
WORLD_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
INTERNAL_IDENTITY_FIELDS = frozenset({"instance_id", "revision", "content_digest"})


def validate_world_id(world_id: str) -> str:
    """严格校验 world_id，防止路径穿越攻击"""
    if not isinstance(world_id, str) or not WORLD_ID_PATTERN.fullmatch(world_id):
        raise ValueError(
            "world_id 仅允许 1~64 位字母、数字、下划线或连字符，禁止包含路径分隔符或特殊字符"
        )
    return world_id


class WorldConflictError(FileExistsError):
    """世界观剧本 ID 冲突或版本冲突异常（API 层映射为 409）"""


class WorldTemplate(BaseModel):
    """外部可注入的世界观剧本插件 Schema（节点、敌人与通用规则均可选）"""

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
    scenario: ScenarioConfig | None = Field(
        default=None,
        description="可选：V0.2 声明式任务与结局规则（为空则沿用默认清空终局首领通关逻辑）",
    )

    @field_validator("world_id")
    @classmethod
    def _check_world_id(cls, value: str) -> str:
        return validate_world_id(value)


def compute_template_digest(template: WorldTemplate) -> str:
    """计算模板规范化内容的 SHA-256 摘要，用于检测外部直接修改 JSON。"""
    canonical = json.dumps(
        template.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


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


def _summarize_template(tpl: WorldTemplate) -> dict[str, Any]:
    return {
        "world_id": tpl.world_id,
        "title": tpl.title,
        "genre": tpl.genre,
        "goal": tpl.goal,
        "node_count": len(tpl.nodes),
        "enemy_count": len(tpl.enemies),
        "has_scenario": tpl.scenario is not None,
        "has_static_map": bool(tpl.nodes),
        "map_config": tpl.map_config.model_dump(mode="json"),
        "content_digest": compute_template_digest(tpl),
    }


def list_world_templates_with_diagnostics(
    worlds_dir: Path = WORLDS_DIR,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """扫描所有 JSON 剧本文件，返回 (有效剧本摘要列表, 损坏文件诊断列表)，单文件损坏不阻塞其他世界。"""
    worlds_dir.mkdir(parents=True, exist_ok=True)
    summaries: list[dict[str, Any]] = []
    diagnostics: list[dict[str, str]] = []
    for path in sorted(worlds_dir.glob("*.json")):
        try:
            tpl = load_world_template_from_file(path)
            summaries.append(_summarize_template(tpl))
        except Exception as exc:
            diagnostics.append({"filename": path.name, "error": str(exc)})
    return summaries, diagnostics


def list_world_templates(worlds_dir: Path = WORLDS_DIR) -> list[dict]:
    """扫描所有可用的 JSON 剧本插件（仅返回有效列表，兼容旧调用方）"""
    summaries, _ = list_world_templates_with_diagnostics(worlds_dir)
    return summaries


def load_world_template_from_file(path: Path) -> WorldTemplate:
    raw = json.loads(path.read_text(encoding="utf-8"))
    tpl = WorldTemplate.model_validate(raw)
    validate_world_connectivity(tpl)
    return tpl


def find_world_template_path(world_id: str, worlds_dir: Path = WORLDS_DIR) -> Path | None:
    """扫描目录中所有有效 JSON，按内部 world_id 定位文件路径（不局限于文件名）。"""
    validate_world_id(world_id)
    if not worlds_dir.exists():
        return None
    for path in sorted(worlds_dir.glob("*.json")):
        try:
            tpl = load_world_template_from_file(path)
        except Exception:
            continue
        if tpl.world_id == world_id:
            return path
    return None


def load_world_template(world_id: str, worlds_dir: Path = WORLDS_DIR) -> WorldTemplate:
    validate_world_id(world_id)
    for path in sorted(worlds_dir.glob("*.json")):
        try:
            tpl = load_world_template_from_file(path)
        except Exception:
            continue
        if tpl.world_id == world_id:
            return tpl
    raise ValueError(f"未找到世界观剧本插件: {world_id}")


def _reject_internal_identity(raw_data: dict[str, Any]) -> None:
    forbidden = sorted(INTERNAL_IDENTITY_FIELDS.intersection(raw_data.keys()))
    if forbidden:
        raise ValueError(f"导入或保存的模板不得包含内部身份字段: {', '.join(forbidden)}")


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    """同目录临时文件写入后原子替换，避免进程中断导致损坏 JSON。"""
    base_dir = target.parent.resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(dir=str(base_dir), prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def save_world_template(
    raw_data: dict,
    worlds_dir: Path = WORLDS_DIR,
    *,
    create_only: bool = False,
) -> WorldTemplate:
    """校验并原子写入外部剧本 JSON；create_only=True 时扫描所有有效文件防止同名覆盖。"""
    if not isinstance(raw_data, dict):
        raise ValueError("剧本数据必须是 JSON 对象")
    _reject_internal_identity(raw_data)

    tpl = WorldTemplate.model_validate(raw_data)
    validate_world_id(tpl.world_id)
    validate_world_connectivity(tpl)

    base_dir = worlds_dir.resolve()
    base_dir.mkdir(parents=True, exist_ok=True)

    existing_path = find_world_template_path(tpl.world_id, base_dir)
    if create_only and existing_path is not None:
        raise WorldConflictError(f"已存在相同的 world_id: {tpl.world_id}，请使用另存为或显式替换")

    target = existing_path if existing_path is not None else (base_dir / f"{tpl.world_id}.json").resolve()
    if target.parent != base_dir:
        raise ValueError("非法剧本路径：禁止写入剧本目录之外的位置")

    _atomic_write_json(target, tpl.model_dump(mode="json"))
    return tpl


def patch_world_template(
    world_id: str,
    patch_data: dict[str, Any],
    worlds_dir: Path = WORLDS_DIR,
) -> WorldTemplate:
    """局部更新世界观剧本：未提交字段（包括 nodes / enemies / start_node_id / map_config / scenario）保持原值。"""
    if not isinstance(patch_data, dict):
        raise ValueError("局部更新数据必须是 JSON 对象")
    validate_world_id(world_id)
    _reject_internal_identity(patch_data)

    existing = load_world_template(world_id, worlds_dir)
    merged = existing.model_dump(mode="json")
    for key, value in patch_data.items():
        if key == "world_id":
            if value != world_id:
                raise ValueError("局部更新不允许修改 world_id，请使用另存为")
            continue
        merged[key] = value

    tpl = WorldTemplate.model_validate(merged)
    validate_world_connectivity(tpl)

    base_dir = worlds_dir.resolve()
    existing_path = find_world_template_path(world_id, base_dir)
    target = existing_path if existing_path is not None else (base_dir / f"{world_id}.json").resolve()
    if target.parent != base_dir:
        raise ValueError("非法剧本路径：禁止写入剧本目录之外的位置")

    _atomic_write_json(target, tpl.model_dump(mode="json"))
    return tpl


def delete_world_template(world_id: str, worlds_dir: Path = WORLDS_DIR) -> bool:
    """删除指定的世界观剧本 JSON 文件"""
    validate_world_id(world_id)
    for path in sorted(worlds_dir.glob("*.json")):
        try:
            tpl = load_world_template_from_file(path)
            if tpl.world_id == world_id:
                path.unlink()
                return True
        except Exception:
            continue
    return False
