import json
import random
from typing import Any
import uuid

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.core.llm_utils import strip_code_fence
from app.core.models import Item, VALID_ATTRS, normalize_shape_matrix
from app.core.pixel_icons import ICON_TYPES, sanitize_icon

# 物品生成输出上限（使用 icon_type 枚举替代 64 字符像素矩阵，大幅缩短生成耗时）
ITEM_GEN_MAX_TOKENS = 800

# 确定性数值安全边界：防止 LLM 生成破坏平衡的数值或超大占格
RARITY_LIMITS: dict[str, dict[str, int]] = {
    "common": {"min_mod": 1, "max_mod": 4, "max_attrs": 1, "max_w": 2, "max_h": 2, "max_cells": 3},
    "rare": {"min_mod": 4, "max_mod": 8, "max_attrs": 2, "max_w": 3, "max_h": 3, "max_cells": 4},
    "epic": {"min_mod": 7, "max_mod": 12, "max_attrs": 2, "max_w": 3, "max_h": 3, "max_cells": 5},
}

# 按品质提供的多样不规则兜底形状（L/T/Z/拐角/十字等，避免全是单调矩形）
_FALLBACK_SHAPES: dict[str, list[list[list[int]]]] = {
    "common": [
        [[1]],
        [[1, 1]],
        [[1, 0], [1, 1]],  # 小 L 角
    ],
    "rare": [
        [[1, 0], [1, 0], [1, 1]],  # L 形（弯刀/手枪/拐杖）
        [[1, 1, 1], [0, 1, 0]],    # T 形（战斧/重锤）
        [[1, 1, 0], [0, 1, 1]],    # Z 形（锁链/异形组件）
        [[1, 0], [1, 1]],          # 拐角
    ],
    "epic": [
        [[0, 1, 0], [1, 1, 1], [0, 1, 0]],  # 十字形（圣徽/核心）
        [[1, 1, 1], [0, 1, 0], [0, 1, 0]],  # 长 T 形（双手巨斧/法杖）
        [[1, 0], [1, 0], [1, 1]],           # L 形
        [[1, 1, 0], [0, 1, 1]],             # Z 形
    ],
}

ITEM_GEN_SYSTEM_PROMPT = """你负责根据【世界观背景】、【掉落情境】与指定的【品质列表】，设计贴合当前场景的物品。
只输出严格 JSON 数组（不要加 markdown 代码块），长度必须与 rarities 一致。

每个元素格式：
{
  "name": "具体朴实的中文物品名（2~7字，如“缺口战斧”“弯曲手铳”“裂屏终端”“旧铜十字徽”）",
  "description": "10~28字，只写材质、磨损痕迹或实际用途",
  "rarity": "common | rare | epic（严格等于指定品质）",
  "shape": "二维 0/1 整数矩阵，1 表示物品实际占据的格子，0 表示空缺格（最大 3x3）。请根据物品真实轮廓设计形状，不要全是单调长条！例如：小药瓶/芯片 [[1]]，拐角/短柄 [[1,0],[1,1]]，手枪/弯刀 L形 [[1,0],[1,0],[1,1]]，战斧/重锤 T形 [[1,1,1],[0,1,0]]，锁链/导管 Z形 [[1,1,0],[0,1,1]]，圣徽/核心 十字形 [[0,1,0],[1,1,1],[0,1,0]]",
  "modifiers": {"strength|dexterity|intelligence|fortune|will|tolerance": 正整数},
  "icon_type": "从以下枚举中选一个最贴合外观的图标类型：blade | axe | gun | staff | shield | armor | potion | ring | relic | scroll | chip | gem | key | boot | crate"
}

写作约束：
- 禁止使用“神秘的”“古老的”“散发着微弱光芒”“仿佛蕴含着力量”等空洞套话；
- 数值范围：common 1条(1~4)，rare 1~2条(4~8)，epic 1~2条(7~12)；
- shape 必须是合法的二维 0/1 数组（如 [[1,1,1],[0,1,0]]），且 1 格之间互相连通。
"""


def _sanitize_shape(raw: dict[str, Any], forced_rarity: str) -> list[list[int]]:
    limits = RARITY_LIMITS.get(forced_rarity, RARITY_LIMITS["common"])
    raw_shape = raw.get("shape")
    if isinstance(raw_shape, list) and raw_shape and all(isinstance(r, list) for r in raw_shape):
        norm = normalize_shape_matrix(raw_shape)
        # 裁剪到品质允许的最大宽高
        clamped = [row[: limits["max_w"]] for row in norm[: limits["max_h"]]]
        clamped = normalize_shape_matrix(clamped)
        ones = sum(sum(r) for r in clamped)
        if 1 <= ones <= limits["max_cells"]:
            return clamped
    # 若未提供 shape 或超限，按品质从不规则形状库中随机抽取
    return [list(r) for r in random.choice(_FALLBACK_SHAPES.get(forced_rarity, _FALLBACK_SHAPES["common"]))]


def _sanitize_item(raw: dict[str, Any], forced_rarity: str) -> Item:
    """对 LLM 生成的原始道具字典做确定性边界钳位与 Schema 校验"""
    limits = RARITY_LIMITS.get(forced_rarity, RARITY_LIMITS["common"])
    shape = _sanitize_shape(raw, forced_rarity)

    raw_mods = raw.get("modifiers") if isinstance(raw.get("modifiers"), dict) else {}
    clean_mods: dict[str, int] = {}
    for k, v in raw_mods.items():
        if k in VALID_ATTRS and len(clean_mods) < limits["max_attrs"]:
            try:
                val = int(v)
            except (TypeError, ValueError):
                continue
            clamped = max(limits["min_mod"], min(limits["max_mod"], val))
            clean_mods[k] = clamped

    name = str(raw.get("name") or "遗落物件").strip()[:16]
    icon_type = raw.get("icon_type") if isinstance(raw.get("icon_type"), str) else None
    if icon_type and icon_type.strip().lower() not in ICON_TYPES:
        icon_type = None
    icon = sanitize_icon(raw.get("icon"), name=name, icon_type=icon_type)

    return Item(
        item_id=f"item_{uuid.uuid4().hex[:8]}",
        name=name,
        description=str(raw.get("description") or "沾着灰尘的实用物件。").strip()[:80],
        rarity=forced_rarity,  # type: ignore[arg-type]
        width=len(shape[0]),
        height=len(shape),
        shape=shape,
        modifiers=clean_mods,
        icon=icon,
    )


def generate_items_via_llm(
    llm: ChatOpenAI,
    world_meta: dict[str, Any],
    context: str,
    rarities: list[str],
) -> list[Item]:
    """调用当前激活的 LLM 动态生成贴合世界观的异形道具，并经确定性规则钳位"""
    if not rarities:
        return []

    prompt_payload = {
        "world_title": world_meta.get("title", ""),
        "genre": world_meta.get("genre", ""),
        "background_prompt": world_meta.get("background_prompt", ""),
        "drop_context": context,
        "rarities": rarities,
    }
    resp = llm.bind(max_tokens=ITEM_GEN_MAX_TOKENS).invoke(
        [
            SystemMessage(content=ITEM_GEN_SYSTEM_PROMPT),
            HumanMessage(content=json.dumps(prompt_payload, ensure_ascii=False)),
        ]
    )
    parsed = json.loads(strip_code_fence(str(resp.content)))
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        raise ValueError("LLM 返回的道具格式不是 JSON 数组")

    items: list[Item] = []
    for idx, forced_rarity in enumerate(rarities):
        raw_entry = parsed[idx] if idx < len(parsed) and isinstance(parsed[idx], dict) else {}
        items.append(_sanitize_item(raw_entry, forced_rarity))
    return items
