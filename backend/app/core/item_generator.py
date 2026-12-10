import json
from typing import Any
import uuid

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.core.models import Item


VALID_ATTRS = ("strength", "dexterity", "intelligence", "fortune", "will", "tolerance")

# 确定性数值安全边界：防止 LLM 生成破坏平衡的数值或超大占格
RARITY_LIMITS: dict[str, dict[str, int]] = {
    "common": {"min_mod": 1, "max_mod": 4, "max_attrs": 1, "max_w": 2, "max_h": 2},
    "rare": {"min_mod": 4, "max_mod": 8, "max_attrs": 2, "max_w": 2, "max_h": 3},
    "epic": {"min_mod": 7, "max_mod": 12, "max_attrs": 2, "max_w": 3, "max_h": 3},
}

ITEM_GEN_SYSTEM_PROMPT = """你负责根据【世界观背景】、【掉落情境】与指定的【品质列表】，设计贴合当前场景的物品。
只输出严格 JSON 数组（不要加 markdown 代码块），长度必须与 rarities 一致。

每个元素格式：
{
  "name": "具体朴实的中文物品名（2~7字，如“缺口短斧”“旧铜打火机”“裂屏终端”）",
  "description": "10~28字，只写材质、磨损痕迹或实际用途",
  "rarity": "common | rare | epic（严格等于指定品质）",
  "width": 1~3 的整数（按实物比例：小件/芯片1x1，短刀1x2，长武器1x3，护甲/箱子2x2）,
  "height": 1~3 的整数,
  "modifiers": {"strength|dexterity|intelligence|fortune|will|tolerance": 正整数}
}

写作约束：
- 禁止使用“神秘的”“古老的”“散发着微弱光芒”“仿佛蕴含着力量”等空洞套话；
- 数值范围：common 1条(1~4)，rare 1~2条(4~8)，epic 1~2条(7~12)。
"""


def _strip_code_fence(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
    return text


def _sanitize_item(raw: dict[str, Any], forced_rarity: str) -> Item:
    """对 LLM 生成的原始道具字典做确定性边界钳位与 Schema 校验"""
    limits = RARITY_LIMITS.get(forced_rarity, RARITY_LIMITS["common"])

    width = max(1, min(limits["max_w"], int(raw.get("width", 1))))
    height = max(1, min(limits["max_h"], int(raw.get("height", 1))))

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

    return Item(
        item_id=f"item_{uuid.uuid4().hex[:8]}",
        name=str(raw.get("name") or "神秘遗物").strip()[:16],
        description=str(raw.get("description") or "散发着奇异气息的战利品。").strip()[:80],
        rarity=forced_rarity,  # type: ignore[arg-type]
        width=width,
        height=height,
        modifiers=clean_mods,
    )


def generate_items_via_llm(
    llm: ChatOpenAI,
    world_meta: dict[str, Any],
    context: str,
    rarities: list[str],
) -> list[Item]:
    """调用当前激活的 LLM 动态生成贴合世界观的道具，并经确定性规则钳位"""
    if not rarities:
        return []

    prompt_payload = {
        "world_title": world_meta.get("title", ""),
        "genre": world_meta.get("genre", ""),
        "background_prompt": world_meta.get("background_prompt", ""),
        "drop_context": context,
        "rarities": rarities,
    }
    resp = llm.invoke(
        [
            SystemMessage(content=ITEM_GEN_SYSTEM_PROMPT),
            HumanMessage(content=json.dumps(prompt_payload, ensure_ascii=False)),
        ]
    )
    parsed = json.loads(_strip_code_fence(str(resp.content)))
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        raise ValueError("LLM 返回的道具格式不是 JSON 数组")

    items: list[Item] = []
    for idx, forced_rarity in enumerate(rarities):
        raw_entry = parsed[idx] if idx < len(parsed) and isinstance(parsed[idx], dict) else {}
        items.append(_sanitize_item(raw_entry, forced_rarity))
    return items
