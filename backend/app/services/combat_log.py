from typing import Any

_ATTR_CN: dict[str, str] = {
    "strength": "力量",
    "dexterity": "敏捷",
    "intelligence": "智力",
    "fortune": "运气",
    "will": "意志",
    "tolerance": "耐受",
}

_OUTCOME_CN: dict[str, str] = {
    "critical_success": "大成功",
    "success": "成功",
    "hard_success": "艰难成功",
    "failure": "未命中",
    "critical_failure": "大失败",
}


def summarize_enemy_turns(enemy_turns: list[dict[str, Any]]) -> list[str]:
    parts: list[str] = []
    for turn in enemy_turns:
        name = turn.get("attacker_name") or "敌人"
        dmg = int(turn.get("damage") or 0)
        healed = int(turn.get("healed_hp") or 0)
        backlash = int(turn.get("backlash_damage") or 0)
        status = turn.get("applied_status")
        if dmg > 0:
            seg = f"{name} -{dmg}HP"
            if status:
                seg += f"({status})"
            parts.append(seg)
        elif healed > 0:
            parts.append(f"{name} 恢复+{healed}HP")
        elif status:
            parts.append(f"{name} 施加「{status}」")
        elif backlash > 0:
            parts.append(f"{name} 反噬-{backlash}HP")
        else:
            parts.append(f"{name} 未命中")
    return parts


def build_minimal_combat_log(action_kind: str, result: dict[str, Any]) -> str:
    """生成写入对话框的最简一行战斗记录"""
    segments: list[str] = []

    if action_kind == "attack":
        attr_cn = _ATTR_CN.get(str(result.get("attr_name") or ""), "攻击")
        target = result.get("defender_name") or "敌人"
        if not result.get("player_acted", True):
            segments.append("未及出手")
        else:
            roll = result.get("attack_result") or {}
            outcome_cn = _OUTCOME_CN.get(str(roll.get("outcome") or ""), "")
            dmg = int(result.get("damage") or 0)
            backlash = int(result.get("backlash_damage") or 0)
            if dmg > 0:
                seg = f"{attr_cn}攻击「{target}」{outcome_cn} -{dmg}HP"
                if result.get("defender_is_alive") is False:
                    seg += "（击败）"
                segments.append(seg)
            elif backlash > 0:
                segments.append(f"{attr_cn}攻击「{target}」大失败 反噬-{backlash}HP")
            else:
                segments.append(f"{attr_cn}攻击「{target}」未命中")

    elif action_kind == "cast_skill":
        skill_name = result.get("skill_name") or "技能"
        synergy = result.get("synergy_triggered") or {}
        syn_prefix = f"【{synergy['label']}】" if synergy.get("label") else ""
        if result.get("defender_name"):
            target = result["defender_name"]
            if not result.get("player_acted", True):
                segments.append(f"未能释放「{skill_name}」")
            else:
                dmg = int(result.get("damage") or 0)
                backlash = int(result.get("backlash_damage") or 0)
                eff = result.get("applied_effect") or {}
                if dmg > 0:
                    seg = f"{syn_prefix}「{skill_name}」→「{target}」-{dmg}HP"
                    if eff.get("name"):
                        seg += f"({eff['name']})"
                    if result.get("defender_is_alive") is False:
                        seg += "（击败）"
                    segments.append(seg)
                elif backlash > 0:
                    segments.append(f"「{skill_name}」大失败 反噬-{backlash}HP")
                else:
                    segments.append(f"{syn_prefix}「{skill_name}」→「{target}」未命中")
        else:
            sub: list[str] = []
            healed = int(result.get("healed_hp") or 0)
            if healed > 0:
                sub.append(f"+{healed}HP")
            if result.get("cleansed_status"):
                sub.append(f"净化「{result['cleansed_status']}」")
            eff = result.get("applied_effect") or {}
            if eff.get("name"):
                sub.append(f"获得「{eff['name']}」")
            if synergy.get("mp_refund"):
                sub.append(f"+{synergy['mp_refund']}MP")
            detail = " ".join(sub) if sub else "生效"
            segments.append(f"{syn_prefix}释放「{skill_name}」{detail}")

    elif action_kind == "use_item":
        item_name = result.get("item_name") or "道具"
        sub = []
        if int(result.get("healed_hp") or 0) > 0:
            sub.append(f"+{result['healed_hp']}HP")
        if int(result.get("healed_mp") or 0) > 0:
            sub.append(f"+{result['healed_mp']}MP")
        detail = " ".join(sub) if sub else "已使用"
        prefix = "快速道具" if result.get("quick_action") else "使用"
        segments.append(f"{prefix}「{item_name}」{detail}")

    elif action_kind == "defend":
        mp_gain = int(result.get("healed_mp") or 0)
        segments.append(f"防守架势（受击减半 +{mp_gain}MP -5压力）")

    enemy_parts = summarize_enemy_turns(result.get("enemy_turns") or [])
    if enemy_parts:
        segments.append("敌方: " + "、".join(enemy_parts))

    if result.get("victory"):
        segments.append("通关胜利")
    elif result.get("combat_ended"):
        segments.append("战斗胜利")
    elif result.get("attacker_is_alive") is False or result.get("player_is_alive") is False:
        segments.append("角色阵亡")

    return " · ".join(segments)


def is_snapshot_in_combat(snap: dict[str, Any]) -> bool:
    node = snap.get("current_node") or {}
    evt = node.get("active_event") or {}
    return bool(
        evt.get("event_type") == "combat"
        and not node.get("event_resolved")
        and any(e.get("is_alive") for e in (snap.get("node_enemies") or []))
    )
