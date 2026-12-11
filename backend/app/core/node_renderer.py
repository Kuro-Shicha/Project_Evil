import json
import random
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.core.llm_utils import parse_llm_json
from app.core.models import EventType, MapNode, NodeType


NODE_RENDER_PROMPT = """你是 TRPG 地图与事件生成助手。
玩家刚刚首次踏入一个尚未探索的区域，系统已经用确定性规则决定了该区域的【节点类型、深度层级、难度】以及【本次触发的随机事件类型（combat / encounter / rest）】。
请你结合【世界观题材、背景、本局目标、上一区域名称】以及【检索到的世界书/前序线索(rag_context)】，为这个新区域和当前随机事件生成简练、克制、画面感强的中文设定（与既有世界观和已发生伏笔自然呼应，避免地名与风格割裂），并输出严格 JSON（不要加 markdown 代码块）：

{
  "node_name": "3~8个字的地名，贴合世界观，不要和上一区域重名",
  "node_description": "35~75字的环境描写，平铺直叙的描写，要让用户迅速了解情况，禁止浮夸比喻与反问",
  "event_title": "4~8个字的随机事件标题",
  "event_description": "35~75字的事件具体情况，必须严格符合指定的 event_type；若传入了 scenario_choices，事件标题和描述必须与这些固定选项完全贴合，禁止编造与选项无关的剧情",
  "enemy_name": "仅当 need_enemy_name 为 true 时填写 3~8 个字的敌人名称，否则留空字符串"
}

只返回合法 JSON。
"""

FALLBACK_NAMES: dict[str, dict[NodeType, list[str]]] = {
    "cyber": {
        NodeType.TOWN: ["地下维修站", "霓虹避难所", "旧区补给点", "黑市安全屋"],
        NodeType.SHOP: ["黑市义体摊", "走私中转柜", "地下芯片铺", "霓虹当铺"],
        NodeType.TREASURE: ["封存军械柜", "旧纪元保险库", "遗落空投舱", "加密储物箱"],
        NodeType.EVENT: ["废弃数据塔", "积水地铁口", "断电中继站", "霓虹暗巷"],
        NodeType.COMBAT: ["失控装配线", "警戒封锁区", "帮派据点", "核心机房"],
    },
    "fantasy": {
        NodeType.TOWN: ["边陲营火", "残桥营地", "旧石酒馆", "林间篝火处"],
        NodeType.SHOP: ["行商马车", "灰雾黑市", "流浪杂货摊", "古道交易所"],
        NodeType.TREASURE: ["尘封遗物箱", "古骑士秘匣", "祭司圣物柜", "隐秘藏宝窟"],
        NodeType.EVENT: ["迷雾林道", "荒废石墓", "塌陷古井", "密林祭石"],
        NodeType.COMBAT: ["阴暗兽穴", "裂谷伏击点", "白骨祭坛", "腐化哨塔"],
    },
}


def fallback_node_name(
    node: MapNode, genre: str, avoid_names: set[str] | None = None
) -> str:
    """当 LLM 不可用或超时时的本地降级地名（尽量避开已有地名，避免相邻同名混淆）"""
    if node.is_boss_node:
        return "核心控制室" if "赛博" in genre else "深渊巢穴"
    pool_key = "cyber" if "赛博" in genre else "fantasy"
    choices = FALLBACK_NAMES[pool_key].get(node.node_type, ["未知荒野"])
    avoid = avoid_names or set()
    fresh = [c for c in choices if c not in avoid]
    if fresh:
        return random.choice(fresh)
    base = random.choice(choices)
    return f"{base}·L{node.layer}"


def fallback_node_description(node: MapNode, genre: str) -> str:
    """当 LLM 不可用时的本地降级环境描写"""
    if node.is_boss_node:
        return "这里已是区域最深处，四周弥漫着令人窒息的压迫感，最终目标近在眼前。"
    if "赛博" in genre:
        return "冷白灯管在潮湿金属墙面投下断续光斑，远处传来低沉的电流嗡鸣。"
    return "空气潮湿阴冷，枯枝与碎石散落在小径两侧，微弱光线勉强照出前路轮廓。"


def render_node_content_via_llm(
    llm: Any,
    *,
    world_meta: dict[str, Any],
    node: MapNode,
    event_type: EventType,
    prev_node_name: str | None = None,
    existing_enemy_names: list[str] | None = None,
    need_enemy_name: bool = False,
    rag_context: list[str] | None = None,
    scenario_title: str | None = None,
    scenario_description: str | None = None,
    scenario_choices: list[str] | None = None,
) -> dict[str, str]:
    """调用当前激活的 LLM 为首次踏入的节点懒渲染地名、环境描写与随机事件细节（支持注入 GM 视角 RAG 设定/伏笔）"""
    payload: dict[str, Any] = {
        "world_title": world_meta.get("title", ""),
        "genre": world_meta.get("genre", "暗黑奇幻"),
        "background_prompt": world_meta.get("background_prompt", ""),
        "goal": world_meta.get("goal", ""),
        "node_layer": node.layer,
        "node_type": node.node_type.value,
        "difficulty": node.difficulty,
        "is_boss_node": node.is_boss_node,
        "prev_node_name": prev_node_name or "",
        "event_type": event_type.value,
        "existing_enemy_names": existing_enemy_names or [],
        "need_enemy_name": need_enemy_name,
        "rag_context": rag_context or [],
    }
    if scenario_choices:
        payload["scenario_title"] = scenario_title or ""
        payload["scenario_description"] = scenario_description or ""
        payload["scenario_choices"] = scenario_choices
    resp = llm.invoke(
        [
            SystemMessage(content=NODE_RENDER_PROMPT),
            HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
        ]
    )
    data = parse_llm_json(str(resp.content), error_context="LLM 节点渲染")
    return {
        "node_name": str(data.get("node_name", "")).strip()[:16],
        "node_description": str(data.get("node_description", "")).strip()[:160],
        "event_title": str(data.get("event_title", "")).strip()[:16],
        "event_description": str(data.get("event_description", "")).strip()[:180],
        "enemy_name": str(data.get("enemy_name", "")).strip()[:16],
    }
