import json
from typing import Any
import uuid

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.core.llm_utils import parse_llm_json
from app.core.models import Skill, VALID_ATTRS

SKILL_GEN_SYSTEM_PROMPT = """你是一个 TRPG 技能设计师，负责根据【角色定位/世界观背景/领悟事件】为玩家设计 1 个独特且贴合语境的消耗魔力(MP)技能。
只输出严格 JSON 对象（不要加 markdown 代码块）：

{
  "name": "2~6字中文技能名（可以中二点，如：“星爆气流斩”、“月牙天冲”、“必胜登龙斩”）",
  "description": "12~34字，说明动作画面与实际战术效果",
  "attr_name": "strength|dexterity|intelligence|fortune|will|tolerance",
  "mp_cost": 8~22 的整数,
  "target_type": "enemy 或 self",
  "effect_type": "damage | debuff_attack | heal | buff",
  "damage_bonus": 0~10 的整数（仅 enemy 技能有效，self 技能填 0）,
  "heal_amount": 0~28 的整数（仅 heal 技能有效，其他填 0）,
  "pierce_tolerance": true 或 false（法术/精神/脉冲类技能填 true，物理类填 false）,
  "status_name": "2~6字状态名或 null（如“破甲”“致盲”“动摇”“战意”）",
  "status_modifier": {"属性名": 整数}（enemy 减益填 -30~-5 的负整数，self 增益填 5~30 的正整数，最多 3 条属性；无状态填 {}）,
  "status_duration": 2~4 的整数,
  "synergy_role": "setup | detonate | echo | sustain（setup=起手挂印, detonate=引爆带减益目标伤害×1.5并返蓝, echo=接在其他技能后耗蓝减半并减冷却, sustain=共鸣续航）",
  "cooldown": 1 或 2（整数）
}

约束：
- 必须避开 existing_names 中已有的技能名；
- 禁止空洞浮夸词（如“毁天灭地”“终极奥义”）；
- 数值严格控制在合理范围，后端规则引擎会对所有数值执行硬钳位。
"""

# 离线或 LLM 异常时的兜底技能模板（按主属性兜底，确保建卡与事件永不中断）
_FALLBACK_BY_ATTR: dict[str, dict[str, Any]] = {
    "strength": {
        "name": "裂甲重劈",
        "description": "凝聚魔力于兵刃全力下劈，造成额外伤害并削弱敌人耐受。",
        "attr_name": "strength",
        "mp_cost": 10,
        "target_type": "enemy",
        "effect_type": "debuff_attack",
        "damage_bonus": 6,
        "heal_amount": 0,
        "pierce_tolerance": False,
        "status_name": "破甲",
        "status_modifier": {"tolerance": -12},
        "status_duration": 3,
        "synergy_role": "setup",
        "cooldown": 1,
    },
    "dexterity": {
        "name": "疾影袭目",
        "description": "借魔力加速突袭要害，造成伤害并削弱敌人敏捷与力量；接在任意其他技能后触发连携追击。",
        "attr_name": "dexterity",
        "mp_cost": 10,
        "target_type": "enemy",
        "effect_type": "debuff_attack",
        "damage_bonus": 4,
        "heal_amount": 0,
        "pierce_tolerance": False,
        "status_name": "致盲",
        "status_modifier": {"dexterity": -12, "strength": -6},
        "status_duration": 3,
        "synergy_role": "echo",
        "cooldown": 1,
    },
    "intelligence": {
        "name": "秘法脉冲",
        "description": "释放压缩魔力冲击穿透护甲；攻击带负面状态的敌人时触发连携引爆，伤害×1.5并返还4MP。",
        "attr_name": "intelligence",
        "mp_cost": 12,
        "target_type": "enemy",
        "effect_type": "debuff_attack",
        "damage_bonus": 9,
        "heal_amount": 0,
        "pierce_tolerance": True,
        "status_name": "干扰",
        "status_modifier": {"intelligence": -10},
        "status_duration": 2,
        "synergy_role": "detonate",
        "cooldown": 2,
    },
    "will": {
        "name": "凝神愈伤",
        "description": "引导魔力稳固心神、回复生命并驱散负面状态；连携释放或已有增益时触发共鸣回蓝。",
        "attr_name": "will",
        "mp_cost": 14,
        "target_type": "self",
        "effect_type": "heal",
        "damage_bonus": 0,
        "heal_amount": 22,
        "pierce_tolerance": False,
        "status_name": None,
        "status_modifier": {},
        "status_duration": 2,
        "synergy_role": "sustain",
        "cooldown": 2,
    },
    "fortune": {
        "name": "厄运标记",
        "description": "以魔力牵引变数击中破绽，削弱敌人运气与敏捷，为后续引爆技能铺路。",
        "attr_name": "fortune",
        "mp_cost": 10,
        "target_type": "enemy",
        "effect_type": "debuff_attack",
        "damage_bonus": 3,
        "heal_amount": 0,
        "pierce_tolerance": True,
        "status_name": "厄运",
        "status_modifier": {"fortune": -12, "dexterity": -6},
        "status_duration": 3,
        "synergy_role": "setup",
        "cooldown": 1,
    },
    "tolerance": {
        "name": "铁壁凝息",
        "description": "强化体魄提升耐受与力量；接在任意其他技能后触发共鸣增幅，额外回蓝并延长增益。",
        "attr_name": "tolerance",
        "mp_cost": 10,
        "target_type": "self",
        "effect_type": "buff",
        "damage_bonus": 0,
        "heal_amount": 0,
        "pierce_tolerance": False,
        "status_name": "铁壁",
        "status_modifier": {"tolerance": 12, "strength": 6},
        "status_duration": 3,
        "synergy_role": "sustain",
        "cooldown": 2,
    },
}


def sanitize_skill(raw: dict[str, Any], fallback_attr: str = "strength") -> Skill:
    """对 LLM 生成的技能原始字典执行确定性边界钳位与 Schema 校验"""
    attr = str(raw.get("attr_name") or fallback_attr).strip()
    if attr not in VALID_ATTRS:
        attr = fallback_attr if fallback_attr in VALID_ATTRS else "strength"

    target_type = str(raw.get("target_type") or "enemy").strip()
    if target_type not in ("enemy", "self"):
        target_type = "enemy"

    effect_type = str(raw.get("effect_type") or "").strip()
    if target_type == "self":
        if effect_type not in ("heal", "buff"):
            effect_type = "heal" if int(raw.get("heal_amount") or 0) > 0 else "buff"
    else:
        if effect_type not in ("damage", "debuff_attack"):
            effect_type = "debuff_attack"

    try:
        mp_cost = max(8, min(25, int(raw.get("mp_cost", 10))))
    except (TypeError, ValueError):
        mp_cost = 10

    try:
        damage_bonus = (
            max(0, min(12, int(raw.get("damage_bonus", 4)))) if target_type == "enemy" else 0
        )
    except (TypeError, ValueError):
        damage_bonus = 4 if target_type == "enemy" else 0

    try:
        heal_amount = (
            max(10, min(32, int(raw.get("heal_amount", 20)))) if effect_type == "heal" else 0
        )
    except (TypeError, ValueError):
        heal_amount = 20 if effect_type == "heal" else 0

    pierce_tolerance = bool(raw.get("pierce_tolerance", attr in ("intelligence", "will")))

    raw_mods = raw.get("status_modifier") if isinstance(raw.get("status_modifier"), dict) else {}
    clean_mods: dict[str, int] = {}
    for k, v in raw_mods.items():
        if k not in VALID_ATTRS or len(clean_mods) >= 3:
            continue
        try:
            val = int(v)
        except (TypeError, ValueError):
            continue
        if target_type == "enemy":
            mag = max(5, min(30, abs(val)))
            clean_mods[k] = -mag
        else:
            mag = max(5, min(30, abs(val)))
            clean_mods[k] = mag

    # 若声明为 debuff_attack / buff 但未给合法修正，自动补齐一条合理修正
    if effect_type == "debuff_attack" and not clean_mods:
        clean_mods = {"tolerance": -10}
    elif effect_type == "buff" and not clean_mods:
        clean_mods = {attr: 10}

    raw_status_name = raw.get("status_name")
    status_name = (
        str(raw_status_name).strip()[:8]
        if raw_status_name and str(raw_status_name).strip().lower() != "null"
        else None
    )
    if clean_mods and not status_name:
        status_name = "破绽" if target_type == "enemy" else "专注"

    try:
        status_duration = max(2, min(4, int(raw.get("status_duration", 3))))
    except (TypeError, ValueError):
        status_duration = 3

    name = str(raw.get("name") or "").strip()[:10]
    if not name:
        name = _FALLBACK_BY_ATTR.get(attr, _FALLBACK_BY_ATTR["strength"])["name"]

    desc = str(raw.get("description") or "").strip()[:80]
    if not desc:
        desc = _FALLBACK_BY_ATTR.get(attr, _FALLBACK_BY_ATTR["strength"])["description"]

    raw_role = str(raw.get("synergy_role") or "").strip()
    if raw_role not in ("setup", "detonate", "echo", "sustain"):
        if target_type == "self":
            raw_role = "sustain"
        elif effect_type == "damage":
            raw_role = "detonate"
        else:
            raw_role = "setup"

    try:
        cooldown = max(1, min(2, int(raw.get("cooldown", 2 if raw_role in ("detonate", "sustain") else 1))))
    except (TypeError, ValueError):
        cooldown = 2 if raw_role in ("detonate", "sustain") else 1

    return Skill(
        skill_id=f"skill_{uuid.uuid4().hex[:8]}",
        name=name,
        description=desc,
        attr_name=attr,  # type: ignore[arg-type]
        mp_cost=mp_cost,
        target_type=target_type,  # type: ignore[arg-type]
        effect_type=effect_type,  # type: ignore[arg-type]
        damage_bonus=damage_bonus,
        heal_amount=heal_amount,
        pierce_tolerance=pierce_tolerance,
        status_name=status_name,
        status_modifier=clean_mods,
        status_duration=status_duration,
        synergy_role=raw_role,  # type: ignore[arg-type]
        cooldown=cooldown,
    )


def fallback_skill_for_attr(
    preferred_attr: str = "strength",
    existing_names: set[str] | None = None,
) -> Skill:
    """离线/容错兜底：按主属性挑选一个不重名的技能"""
    taken = existing_names or set()
    attr = preferred_attr if preferred_attr in _FALLBACK_BY_ATTR else "strength"
    ordered_attrs = [attr] + [a for a in VALID_ATTRS if a != attr]
    for candidate_attr in ordered_attrs:
        tpl = _FALLBACK_BY_ATTR[candidate_attr]
        if tpl["name"] not in taken:
            return Skill(skill_id=f"skill_{uuid.uuid4().hex[:8]}", **tpl)
    # 极端情况：全部兜底名已被占用，加后缀区分
    base = dict(_FALLBACK_BY_ATTR[attr])
    base["name"] = f"{base['name']}·改"
    return Skill(skill_id=f"skill_{uuid.uuid4().hex[:8]}", **base)


def generate_skill_via_llm(
    llm: ChatOpenAI,
    context: str,
    world_meta: dict[str, Any] | None = None,
    preferred_attr: str = "strength",
    existing_names: list[str] | None = None,
) -> Skill:
    """调用当前激活的 LLM 动态生成 1 个贴合角色/事件的技能，并经确定性规则钳位"""
    payload = {
        "world_title": (world_meta or {}).get("title", ""),
        "genre": (world_meta or {}).get("genre", ""),
        "background_prompt": (world_meta or {}).get("background_prompt", ""),
        "preferred_attr": preferred_attr,
        "existing_names": existing_names or [],
        "context": context,
    }
    resp = llm.bind(max_tokens=600).invoke(
        [
            SystemMessage(content=SKILL_GEN_SYSTEM_PROMPT),
            HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
        ]
    )
    parsed = parse_llm_json(str(resp.content), error_context="LLM 返回的技能格式")
    return sanitize_skill(parsed, fallback_attr=preferred_attr)
