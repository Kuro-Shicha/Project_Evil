"""纯战斗规则引擎：敌人意图 AI、闪避修正、先攻排序与敌人行动结算（无 DB 依赖）。"""

from collections.abc import Callable
import random
from typing import Any

from app.core.dice import CheckOutcome, roll_check
from app.core.models import EnemyIntent, Entity, StatusEffect
from app.services.rules.entity_rules import apply_status_effect


COMBAT_ATTACK_ATTRS = ("strength", "dexterity", "intelligence")
SPELL_MP_COST = 10
ENEMY_SPELL_MP_COST = 10


def choose_enemy_intent(enemy: Entity) -> str:
    """
    根据敌人基础属性倾向、当前 MP 与血量选择多样化战术意图：
    使用基础属性计算权重，防止玩家削弱敌人某属性后敌人“作弊”完全切走而不受影响。
    """
    base = enemy.attributes
    weights: dict[str, float] = {
        "power_attack": max(15.0, float(base.strength) * 0.9),
        "agile_strike": max(12.0, float(base.dexterity) * 0.85),
        "intimidate": max(8.0, float(base.will) * 0.45),
    }
    if enemy.mp >= ENEMY_SPELL_MP_COST and base.intelligence >= 30:
        weights["spell_cast"] = float(base.intelligence) * 0.75
    if enemy.hp < int(enemy.max_hp * 0.65):
        weights["guard_recover"] = max(12.0, float(base.tolerance) * 0.65)

    actions = list(weights.keys())
    probs = list(weights.values())
    return random.choices(actions, weights=probs, k=1)[0]


def compute_evasion_modifier(attacker: Entity, defender: Entity) -> int:
    """敏捷差决定闪避修正：削弱敌人敏捷会直接降低玩家攻击难度，反之高敏捷敌人更难命中。"""
    atk_dex = attacker.get_effective_attributes().dexterity
    def_dex = defender.get_effective_attributes().dexterity
    return max(-10, min(15, (def_dex - atk_dex) // 3))


def build_enemy_intent(
    enemy: Entity,
    player: Entity | None = None,
    *,
    choose_intent_fn: Callable[[Entity], str] = choose_enemy_intent,
) -> EnemyIntent:
    """为存活敌人预生成下一回合的明牌意图与预计伤害（杀戮尖塔式战术预告）。"""
    intent = choose_intent_fn(enemy)
    eff = enemy.get_effective_attributes()
    p_tol = player.get_effective_attributes().tolerance if player else 35
    p_will = player.get_effective_attributes().will if player else 35

    if intent == "power_attack":
        est = max(7, eff.strength // 2 - p_tol // 4 + 2)
        return EnemyIntent(
            action_type="power_attack",
            label="强力猛击",
            attr_name="strength",
            estimated_damage=est,
            summary=f"预计 {est} 伤",
        )
    if intent == "agile_strike":
        est = max(6, eff.dexterity // 2 - p_tol // 5)
        return EnemyIntent(
            action_type="agile_strike",
            label="迅捷突袭",
            attr_name="dexterity",
            estimated_damage=est,
            summary=f"预计 {est} 伤 · 高敏",
        )
    if intent == "spell_cast":
        est = max(8, eff.intelligence // 2 - p_will // 5 + 3)
        return EnemyIntent(
            action_type="spell_cast",
            label="秘法冲击",
            attr_name="intelligence",
            estimated_damage=est,
            summary=f"预计 {est} 伤 · 穿甲",
        )
    if intent == "intimidate":
        return EnemyIntent(
            action_type="intimidate",
            label="威慑压迫",
            attr_name="will",
            estimated_damage=0,
            summary="施加「震慑」减攻",
        )
    return EnemyIntent(
        action_type="guard_recover",
        label="重整架势",
        attr_name="tolerance",
        estimated_damage=0,
        summary="回复生命 / 稳固架势",
    )


def split_initiative(
    player: Entity, alive_enemies: list[Entity]
) -> tuple[list[Entity], list[Entity], list[str]]:
    """按有效敏捷划分先攻/后手敌人并生成展示用先攻序列。"""
    player_dex = player.get_effective_attributes().dexterity
    faster = sorted(
        [e for e in alive_enemies if e.get_effective_attributes().dexterity > player_dex],
        key=lambda x: x.get_effective_attributes().dexterity,
        reverse=True,
    )
    slower = sorted(
        [e for e in alive_enemies if e.get_effective_attributes().dexterity <= player_dex],
        key=lambda x: x.get_effective_attributes().dexterity,
        reverse=True,
    )
    order = [e.name for e in faster] + [player.name] + [e.name for e in slower]
    return faster, slower, order


def resolve_enemy_attack(
    enemy: Entity,
    player: Entity,
    difficulty: int,
    *,
    damage_mult: float = 1.0,
    newly_applied_player_statuses: set[str] | None = None,
    newly_applied_enemy_statuses: dict[str, set[str]] | None = None,
    roll_fn: Callable[..., dict[str, Any]] = roll_check,
    choose_intent_fn: Callable[[Entity], str] = choose_enemy_intent,
) -> dict[str, Any]:
    """单个存活敌人的多样化确定性行动回合（严格执行上回合预告的 next_intent，并在结束后刷新下回合意图）。"""
    eff = enemy.get_effective_attributes()
    base = enemy.attributes
    player_eff = player.get_effective_attributes()
    if enemy.next_intent is not None:
        intent = enemy.next_intent.action_type
        if intent == "spell_cast" and enemy.mp < ENEMY_SPELL_MP_COST:
            intent = choose_intent_fn(enemy)
    else:
        intent = choose_intent_fn(enemy)

    morale_penalty = 6 if eff.will <= base.will - 8 else 0
    fortune_penalty = 4 if eff.fortune <= base.fortune - 8 else 0
    extra_diff = morale_penalty + fortune_penalty

    damage = 0
    backlash = 0
    healed_hp = 0
    mp_cost = 0
    applied_status: str | None = None

    if intent == "power_attack":
        action_label = "强力猛击"
        used_attr = "strength"
        stat_val = eff.strength
        eff_diff = max(0, difficulty + extra_diff + compute_evasion_modifier(enemy, player))
        res = roll_fn(stat_val, extra_dice=enemy.extra_dice, difficulty=eff_diff)
        outcome = res["outcome"]
        base_dmg = max(7, stat_val // 2 - player_eff.tolerance // 4 + 2)
        if outcome == CheckOutcome.CRITICAL_SUCCESS:
            damage = base_dmg + 8
        elif outcome == CheckOutcome.SUCCESS:
            damage = base_dmg
        elif outcome == CheckOutcome.HARD_SUCCESS:
            damage = max(1, base_dmg - 4)
        elif outcome == CheckOutcome.CRITICAL_FAILURE:
            backlash = 6 if eff.fortune < base.fortune else 4

    elif intent == "agile_strike":
        action_label = "迅捷突袭"
        used_attr = "dexterity"
        stat_val = eff.dexterity
        eff_diff = max(0, difficulty + extra_diff + compute_evasion_modifier(enemy, player))
        res = roll_fn(stat_val, extra_dice=enemy.extra_dice, difficulty=eff_diff)
        outcome = res["outcome"]
        base_dmg = max(6, stat_val // 2 - player_eff.tolerance // 5)
        if outcome == CheckOutcome.CRITICAL_SUCCESS:
            damage = base_dmg + 6
            eff_obj = StatusEffect(name="失衡", modifier={"dexterity": -8}, duration=2)
            apply_status_effect(player, eff_obj)
            if newly_applied_player_statuses is not None:
                newly_applied_player_statuses.add(eff_obj.name)
            applied_status = eff_obj.name
        elif outcome == CheckOutcome.SUCCESS:
            damage = base_dmg
        elif outcome == CheckOutcome.HARD_SUCCESS:
            damage = max(1, base_dmg - 3)
        elif outcome == CheckOutcome.CRITICAL_FAILURE:
            backlash = 6 if eff.fortune < base.fortune else 4

    elif intent == "spell_cast":
        action_label = "秘法冲击"
        used_attr = "intelligence"
        stat_val = eff.intelligence
        mp_cost = ENEMY_SPELL_MP_COST
        enemy.mp = max(0, enemy.mp - mp_cost)
        eff_diff = max(0, difficulty + extra_diff)
        res = roll_fn(stat_val, extra_dice=enemy.extra_dice, difficulty=eff_diff)
        outcome = res["outcome"]
        base_dmg = max(8, stat_val // 2 - player_eff.will // 5 + 3)
        if outcome == CheckOutcome.CRITICAL_SUCCESS:
            damage = base_dmg + 7
            eff_obj = StatusEffect(name="魔力灼烧", modifier={"intelligence": -8}, duration=2)
            apply_status_effect(player, eff_obj)
            if newly_applied_player_statuses is not None:
                newly_applied_player_statuses.add(eff_obj.name)
            applied_status = eff_obj.name
        elif outcome == CheckOutcome.SUCCESS:
            damage = base_dmg
        elif outcome == CheckOutcome.HARD_SUCCESS:
            damage = max(1, base_dmg - 4)
        elif outcome == CheckOutcome.CRITICAL_FAILURE:
            backlash = 7 if eff.fortune < base.fortune else 5

    elif intent == "intimidate":
        action_label = "威慑压迫"
        used_attr = "will"
        stat_val = eff.will
        will_resist = max(0, (player_eff.will - eff.will) // 4)
        eff_diff = max(0, difficulty + extra_diff + will_resist)
        res = roll_fn(stat_val, extra_dice=enemy.extra_dice, difficulty=eff_diff)
        outcome = res["outcome"]
        if outcome == CheckOutcome.CRITICAL_SUCCESS:
            damage = 5
            eff_obj = StatusEffect(
                name="震慑", modifier={"strength": -10, "will": -8}, duration=2
            )
            apply_status_effect(player, eff_obj)
            if newly_applied_player_statuses is not None:
                newly_applied_player_statuses.add(eff_obj.name)
            applied_status = eff_obj.name
        elif outcome in (CheckOutcome.SUCCESS, CheckOutcome.HARD_SUCCESS):
            eff_obj = StatusEffect(name="震慑", modifier={"strength": -6}, duration=2)
            apply_status_effect(player, eff_obj)
            if newly_applied_player_statuses is not None:
                newly_applied_player_statuses.add(eff_obj.name)
            applied_status = eff_obj.name
        elif outcome == CheckOutcome.CRITICAL_FAILURE:
            eff_obj = StatusEffect(name="士气溃散", modifier={"will": -8}, duration=2)
            apply_status_effect(enemy, eff_obj)
            if newly_applied_enemy_statuses is not None:
                newly_applied_enemy_statuses.setdefault(enemy.entity_id, set()).add(eff_obj.name)
            applied_status = eff_obj.name

    else:  # guard_recover
        action_label = "重整架势"
        used_attr = "tolerance"
        stat_val = eff.tolerance
        eff_diff = max(0, difficulty + extra_diff)
        res = roll_fn(stat_val, extra_dice=enemy.extra_dice, difficulty=eff_diff)
        outcome = res["outcome"]
        if outcome == CheckOutcome.CRITICAL_SUCCESS:
            healed_hp = min(enemy.max_hp - enemy.hp, max(10, stat_val // 3))
            enemy.hp += healed_hp
            eff_obj = StatusEffect(name="架势稳固", modifier={"tolerance": 10}, duration=2)
            apply_status_effect(enemy, eff_obj)
            if newly_applied_enemy_statuses is not None:
                newly_applied_enemy_statuses.setdefault(enemy.entity_id, set()).add(eff_obj.name)
            applied_status = eff_obj.name
        elif outcome in (CheckOutcome.SUCCESS, CheckOutcome.HARD_SUCCESS):
            healed_hp = min(enemy.max_hp - enemy.hp, max(6, stat_val // 4))
            enemy.hp += healed_hp
        elif outcome == CheckOutcome.CRITICAL_FAILURE:
            backlash = 4

    if backlash > 0:
        enemy.hp = max(0, enemy.hp - backlash)
        if enemy.hp == 0:
            enemy.is_alive = False

    if damage > 0:
        if damage_mult < 1.0:
            damage = max(1, int(round(damage * damage_mult)))
        player.hp = max(0, player.hp - damage)
        if player.hp == 0:
            player.is_alive = False

    enemy.next_intent = (
        build_enemy_intent(enemy, player, choose_intent_fn=choose_intent_fn)
        if enemy.is_alive
        else None
    )

    return {
        "attacker_id": enemy.entity_id,
        "attacker_name": enemy.name,
        "defender_id": player.entity_id,
        "action_type": intent,
        "action_label": action_label,
        "attr_name": used_attr,
        "mp_cost": mp_cost,
        "roll": {
            **res,
            "actor_name": f"{enemy.name}({action_label})",
            "attr_name": used_attr,
            "outcome": outcome.value,
        },
        "damage": damage,
        "backlash_damage": backlash,
        "healed_hp": healed_hp,
        "applied_status": applied_status,
        "player_hp": player.hp,
        "player_is_alive": player.is_alive,
        "enemy_hp": enemy.hp,
        "enemy_mp": enemy.mp,
        "enemy_is_alive": enemy.is_alive,
    }


def run_enemy_phase(
    enemies: list[Entity],
    player: Entity,
    difficulty: int,
    *,
    damage_mult: float = 1.0,
    newly_applied_player_statuses: set[str] | None = None,
    newly_applied_enemy_statuses: dict[str, set[str]] | None = None,
    roll_fn: Callable[..., dict[str, Any]] = roll_check,
    choose_intent_fn: Callable[[Entity], str] = choose_enemy_intent,
) -> list[dict[str, Any]]:
    """按有效敏捷从高到低依次执行存活敌人的行动回合。"""
    turns: list[dict[str, Any]] = []
    ordered = sorted(
        enemies,
        key=lambda e: e.get_effective_attributes().dexterity,
        reverse=True,
    )
    for enemy in ordered:
        if not player.is_alive:
            break
        if not enemy.is_alive:
            continue
        turns.append(
            resolve_enemy_attack(
                enemy,
                player,
                difficulty,
                damage_mult=damage_mult,
                newly_applied_player_statuses=newly_applied_player_statuses,
                newly_applied_enemy_statuses=newly_applied_enemy_statuses,
                roll_fn=roll_fn,
                choose_intent_fn=choose_intent_fn,
            )
        )
    return turns
