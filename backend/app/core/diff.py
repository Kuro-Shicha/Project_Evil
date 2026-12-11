from typing import Any
"""此函数用于对比两个世界快照，提取出状态变化列表，供前端渲染和 DM 叙事使用"""

def _collect_entities(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """从快照中汇总所有实体（玩家 + 节点敌人），按 entity_id 索引"""
    entities: dict[str, dict[str, Any]] = {}
    player = snapshot.get("player")
    if player:
        entities[player["entity_id"]] = player
    for enemy in snapshot.get("node_enemies") or []:
        entities[enemy["entity_id"]] = enemy
    return entities


def diff_snapshots(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    """自动对比动作前后的世界快照，产出标准化的状态/属性变化列表"""
    changes: list[dict[str, Any]] = []

    # 1. 节点位置变化
    b_node = before.get("current_node") or {}
    a_node = after.get("current_node") or {}
    if b_node.get("node_id") != a_node.get("node_id"):
        changes.append(
            {
                "scope": "world",
                "field": "current_node",
                "before": b_node.get("node_name"),
                "after": a_node.get("node_name"),
            }
        )

    # 2. 实体状态与有效属性变化（HP / MP / 生死 / 额外骰 / 异常状态 / 6维有效属性）
    b_entities = _collect_entities(before)
    a_entities = _collect_entities(after)
    shared_ids = [eid for eid in a_entities if eid in b_entities]

    for eid in shared_ids:
        b_ent = b_entities[eid]
        a_ent = a_entities[eid]
        name = a_ent.get("name", eid)

        # 数值字段：hp / mp / gold / supplies / stress
        for field in ("hp", "mp", "gold", "supplies", "stress"):
            old_val, new_val = b_ent.get(field), a_ent.get(field)
            if old_val is not None and new_val is not None and old_val != new_val:
                changes.append(
                    {
                        "scope": "entity",
                        "entity_id": eid,
                        "entity_name": name,
                        "field": field,
                        "before": old_val,
                        "after": new_val,
                        "delta": new_val - old_val,
                    }
                )

        # 生死状态
        if b_ent.get("is_alive") != a_ent.get("is_alive"):
            changes.append(
                {
                    "scope": "entity",
                    "entity_id": eid,
                    "entity_name": name,
                    "field": "is_alive",
                    "before": b_ent.get("is_alive"),
                    "after": a_ent.get("is_alive"),
                }
            )

        # 额外骰子池变化
        if b_ent.get("extra_dice") != a_ent.get("extra_dice"):
            changes.append(
                {
                    "scope": "entity",
                    "entity_id": eid,
                    "entity_name": name,
                    "field": "extra_dice",
                    "before": b_ent.get("extra_dice"),
                    "after": a_ent.get("extra_dice"),
                }
            )

        # 异常状态列表变化
        b_effects = [e["name"] for e in (b_ent.get("status_effects") or [])]
        a_effects = [e["name"] for e in (a_ent.get("status_effects") or [])]
        if b_effects != a_effects:
            changes.append(
                {
                    "scope": "entity",
                    "entity_id": eid,
                    "entity_name": name,
                    "field": "status_effects",
                    "before": b_effects,
                    "after": a_effects,
                }
            )

        # 6 维有效属性变化（由异常状态或装备引起）
        b_attrs = b_ent.get("effective_attributes") or {}
        a_attrs = a_ent.get("effective_attributes") or {}
        for attr_name, new_val in a_attrs.items():
            old_val = b_attrs.get(attr_name)
            if old_val is not None and old_val != new_val:
                changes.append(
                    {
                        "scope": "attribute",
                        "entity_id": eid,
                        "entity_name": name,
                        "field": attr_name,
                        "before": old_val,
                        "after": new_val,
                        "delta": new_val - old_val,
                    }
                )

    return changes


def extract_rolls(result: dict[str, Any] | None) -> list[dict[str, Any]]:
    """统一收集单次行动中触发的所有掷骰判定明细（含玩家判定、敌方反击与运气奖励骰）"""
    if not result or "error" in result:
        return []

    rolls: list[dict[str, Any]] = []
    if "attack_result" in result and isinstance(result["attack_result"], dict):
        rolls.append(result["attack_result"])
    if "roll_result" in result and isinstance(result["roll_result"], dict):
        rolls.append(result["roll_result"])
    for turn in result.get("enemy_turns") or []:
        if isinstance(turn, dict) and isinstance(turn.get("roll"), dict):
            rolls.append(turn["roll"])
    bonus = result.get("bonus_dice_event")
    if isinstance(bonus, dict) and "luck_roll" in bonus:
        rolls.append(bonus["luck_roll"])
    return rolls
