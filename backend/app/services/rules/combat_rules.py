"""纯战斗规则引擎（无 DB/Store 依赖）。

设计原则：
1. 确定性与可复现：所有掷骰与 AI 决策均通过可注入回调 (`roll_fn` / `choose_intent_fn`) 完成，
   便于单元测试复现固定随机序列与战斗回放。
2. 开闭原则（OCP）：敌人战术意图通过 `ENEMY_INTENT_BUILDERS` 与 `ENEMY_INTENT_RESOLVERS`
   注册表分发，新增敌人招式只需注册新处理器，无需修改主结算流水线。
3. 单一职责（SRP）：将技能连携收益 (`detonate`/`echo`/`sustain`)、闪避修正、先攻分段
   与单敌结算各自拆为独立纯函数。
"""

from collections.abc import Callable
from dataclasses import dataclass
import random
from typing import Any

from app.core.dice import CheckOutcome, roll_check
from app.core.models import Attributes, EnemyIntent, Entity, Skill, StatusEffect
from app.services.rules.entity_rules import apply_status_effect


COMBAT_ATTACK_ATTRS = ("strength", "dexterity", "intelligence")
SPELL_MP_COST = 10
ENEMY_SPELL_MP_COST = 10

# 防守架势确定性收益常量
DEFEND_DAMAGE_MULTIPLIER = 0.5
DEFEND_MP_GAIN = 8
DEFEND_STRESS_RELIEF = 5

# 敌人属性削弱触发的额外命中惩罚阈值
LOW_MORALE_DROP_THRESHOLD = 8
LOW_FORTUNE_DROP_THRESHOLD = 8


@dataclass
class _EnemyActionOutcome:
    """单个敌人意图执行器的结构化输出，统一交由主流程结算反噬、扣血与下回合预告。"""

    action_label: str
    attr_name: str
    roll_result: dict[str, Any]
    damage: int = 0
    backlash: int = 0
    healed_hp: int = 0
    mp_cost: int = 0
    applied_status: str | None = None


def choose_enemy_intent(enemy: Entity) -> str:
    """根据敌人基础属性倾向、当前 MP 与血量按权重选择战术意图。

    设计说明：刻意读取 `enemy.attributes`（基础属性）而非 `get_effective_attributes()`，
    避免玩家施加减益削弱敌人某项属性后，敌人 AI 自动切走导致削弱策略失效。
    """
    base_attrs = enemy.attributes
    weights: dict[str, float] = {
        "power_attack": max(15.0, float(base_attrs.strength) * 0.9),
        "agile_strike": max(12.0, float(base_attrs.dexterity) * 0.85),
        "intimidate": max(8.0, float(base_attrs.will) * 0.45),
    }
    if enemy.mp >= ENEMY_SPELL_MP_COST and base_attrs.intelligence >= 30:
        weights["spell_cast"] = float(base_attrs.intelligence) * 0.75
    if enemy.hp < int(enemy.max_hp * 0.65):
        weights["guard_recover"] = max(12.0, float(base_attrs.tolerance) * 0.65)

    return random.choices(list(weights.keys()), weights=list(weights.values()), k=1)[0]


def compute_evasion_modifier(attacker: Entity, defender: Entity) -> int:
    """按攻防双方有效敏捷差计算闪避难度修正（区间 [-10, +15]）。

    正值表示防守方更敏捷、攻击方更难命中；负值表示防守方敏捷受限、更容易被命中。
    """
    attacker_dex = attacker.get_effective_attributes().dexterity
    defender_dex = defender.get_effective_attributes().dexterity
    return max(-10, min(15, (defender_dex - attacker_dex) // 3))


# ---------------------------------------------------------------------------
# 敌人明牌意图构建器注册表（OCP：新增意图只需新增构建函数并注册）
# ---------------------------------------------------------------------------

def _build_power_attack_intent(enemy_attrs: Attributes, player_tolerance: int, _player_will: int) -> EnemyIntent:
    estimated_damage = max(7, enemy_attrs.strength // 2 - player_tolerance // 4 + 2)
    return EnemyIntent(
        action_type="power_attack",
        label="强力猛击",
        attr_name="strength",
        estimated_damage=estimated_damage,
        summary=f"预计 {estimated_damage} 伤",
    )


def _build_agile_strike_intent(enemy_attrs: Attributes, player_tolerance: int, _player_will: int) -> EnemyIntent:
    estimated_damage = max(6, enemy_attrs.dexterity // 2 - player_tolerance // 5)
    return EnemyIntent(
        action_type="agile_strike",
        label="迅捷突袭",
        attr_name="dexterity",
        estimated_damage=estimated_damage,
        summary=f"预计 {estimated_damage} 伤 · 高敏",
    )


def _build_spell_cast_intent(enemy_attrs: Attributes, _player_tolerance: int, player_will: int) -> EnemyIntent:
    estimated_damage = max(8, enemy_attrs.intelligence // 2 - player_will // 5 + 3)
    return EnemyIntent(
        action_type="spell_cast",
        label="秘法冲击",
        attr_name="intelligence",
        estimated_damage=estimated_damage,
        summary=f"预计 {estimated_damage} 伤 · 穿甲",
    )


def _build_intimidate_intent(_enemy_attrs: Attributes, _player_tolerance: int, _player_will: int) -> EnemyIntent:
    return EnemyIntent(
        action_type="intimidate",
        label="威慑压迫",
        attr_name="will",
        estimated_damage=0,
        summary="施加「震慑」减攻",
    )


def _build_guard_recover_intent(_enemy_attrs: Attributes, _player_tolerance: int, _player_will: int) -> EnemyIntent:
    return EnemyIntent(
        action_type="guard_recover",
        label="重整架势",
        attr_name="tolerance",
        estimated_damage=0,
        summary="回复生命 / 稳固架势",
    )


IntentBuilderFn = Callable[[Attributes, int, int], EnemyIntent]

ENEMY_INTENT_BUILDERS: dict[str, IntentBuilderFn] = {
    "power_attack": _build_power_attack_intent,
    "agile_strike": _build_agile_strike_intent,
    "spell_cast": _build_spell_cast_intent,
    "intimidate": _build_intimidate_intent,
    "guard_recover": _build_guard_recover_intent,
}


def build_enemy_intent(
    enemy: Entity,
    player: Entity | None = None,
    *,
    choose_intent_fn: Callable[[Entity], str] = choose_enemy_intent,
) -> EnemyIntent:
    """为存活敌人预生成下一回合的明牌意图与预计伤害（杀戮尖塔式战术预告）。"""
    intent_key = choose_intent_fn(enemy)
    enemy_attrs = enemy.get_effective_attributes()
    player_tolerance = player.get_effective_attributes().tolerance if player else 35
    player_will = player.get_effective_attributes().will if player else 35
    builder = ENEMY_INTENT_BUILDERS.get(intent_key, _build_guard_recover_intent)
    return builder(enemy_attrs, player_tolerance, player_will)


def split_initiative(
    player: Entity, alive_enemies: list[Entity]
) -> tuple[list[Entity], list[Entity], list[str]]:
    """按有效敏捷划分先攻/后手敌人并生成展示用先攻序列。"""
    player_dex = player.get_effective_attributes().dexterity
    faster_enemies = sorted(
        [enemy for enemy in alive_enemies if enemy.get_effective_attributes().dexterity > player_dex],
        key=lambda enemy: enemy.get_effective_attributes().dexterity,
        reverse=True,
    )
    slower_enemies = sorted(
        [enemy for enemy in alive_enemies if enemy.get_effective_attributes().dexterity <= player_dex],
        key=lambda enemy: enemy.get_effective_attributes().dexterity,
        reverse=True,
    )
    initiative_order = (
        [enemy.name for enemy in faster_enemies]
        + [player.name]
        + [enemy.name for enemy in slower_enemies]
    )
    return faster_enemies, slower_enemies, initiative_order


# ---------------------------------------------------------------------------
# 敌人行动意图结算器注册表（OCP：每个战术意图独立封装）
# ---------------------------------------------------------------------------

def _record_applied_status(
    target: Entity,
    effect: StatusEffect,
    tracker: set[str] | None = None,
) -> str:
    """施加状态并登记到本回合新施加集合，防止回合末立即被衰减 1 回合。"""
    apply_status_effect(target, effect)
    if tracker is not None:
        tracker.add(effect.name)
    return effect.name


def _resolve_power_attack(
    enemy: Entity,
    player: Entity,
    enemy_attrs: Attributes,
    player_attrs: Attributes,
    base_difficulty: int,
    roll_fn: Callable[..., dict[str, Any]],
    _newly_player_statuses: set[str] | None,
    _newly_enemy_statuses: dict[str, set[str]] | None,
) -> _EnemyActionOutcome:
    effective_difficulty = max(0, base_difficulty + compute_evasion_modifier(enemy, player))
    roll_result = roll_fn(enemy_attrs.strength, extra_dice=enemy.extra_dice, difficulty=effective_difficulty)
    outcome = roll_result["outcome"]
    base_damage = max(7, enemy_attrs.strength // 2 - player_attrs.tolerance // 4 + 2)

    damage = 0
    backlash = 0
    if outcome == CheckOutcome.CRITICAL_SUCCESS:
        damage = base_damage + 8
    elif outcome == CheckOutcome.SUCCESS:
        damage = base_damage
    elif outcome == CheckOutcome.HARD_SUCCESS:
        damage = max(1, base_damage - 4)
    elif outcome == CheckOutcome.CRITICAL_FAILURE:
        backlash = 6 if enemy_attrs.fortune < enemy.attributes.fortune else 4

    return _EnemyActionOutcome(
        action_label="强力猛击",
        attr_name="strength",
        roll_result=roll_result,
        damage=damage,
        backlash=backlash,
    )


def _resolve_agile_strike(
    enemy: Entity,
    player: Entity,
    enemy_attrs: Attributes,
    player_attrs: Attributes,
    base_difficulty: int,
    roll_fn: Callable[..., dict[str, Any]],
    newly_player_statuses: set[str] | None,
    _newly_enemy_statuses: dict[str, set[str]] | None,
) -> _EnemyActionOutcome:
    effective_difficulty = max(0, base_difficulty + compute_evasion_modifier(enemy, player))
    roll_result = roll_fn(enemy_attrs.dexterity, extra_dice=enemy.extra_dice, difficulty=effective_difficulty)
    outcome = roll_result["outcome"]
    base_damage = max(6, enemy_attrs.dexterity // 2 - player_attrs.tolerance // 5)

    damage = 0
    backlash = 0
    applied_status: str | None = None
    if outcome == CheckOutcome.CRITICAL_SUCCESS:
        damage = base_damage + 6
        applied_status = _record_applied_status(
            player,
            StatusEffect(name="失衡", modifier={"dexterity": -8}, duration=2),
            newly_player_statuses,
        )
    elif outcome == CheckOutcome.SUCCESS:
        damage = base_damage
    elif outcome == CheckOutcome.HARD_SUCCESS:
        damage = max(1, base_damage - 3)
    elif outcome == CheckOutcome.CRITICAL_FAILURE:
        backlash = 6 if enemy_attrs.fortune < enemy.attributes.fortune else 4

    return _EnemyActionOutcome(
        action_label="迅捷突袭",
        attr_name="dexterity",
        roll_result=roll_result,
        damage=damage,
        backlash=backlash,
        applied_status=applied_status,
    )


def _resolve_spell_cast(
    enemy: Entity,
    player: Entity,
    enemy_attrs: Attributes,
    player_attrs: Attributes,
    base_difficulty: int,
    roll_fn: Callable[..., dict[str, Any]],
    newly_player_statuses: set[str] | None,
    _newly_enemy_statuses: dict[str, set[str]] | None,
) -> _EnemyActionOutcome:
    mp_cost = ENEMY_SPELL_MP_COST
    enemy.mp = max(0, enemy.mp - mp_cost)
    effective_difficulty = max(0, base_difficulty)
    roll_result = roll_fn(enemy_attrs.intelligence, extra_dice=enemy.extra_dice, difficulty=effective_difficulty)
    outcome = roll_result["outcome"]
    base_damage = max(8, enemy_attrs.intelligence // 2 - player_attrs.will // 5 + 3)

    damage = 0
    backlash = 0
    applied_status: str | None = None
    if outcome == CheckOutcome.CRITICAL_SUCCESS:
        damage = base_damage + 7
        applied_status = _record_applied_status(
            player,
            StatusEffect(name="魔力灼烧", modifier={"intelligence": -8}, duration=2),
            newly_player_statuses,
        )
    elif outcome == CheckOutcome.SUCCESS:
        damage = base_damage
    elif outcome == CheckOutcome.HARD_SUCCESS:
        damage = max(1, base_damage - 4)
    elif outcome == CheckOutcome.CRITICAL_FAILURE:
        backlash = 7 if enemy_attrs.fortune < enemy.attributes.fortune else 5

    return _EnemyActionOutcome(
        action_label="秘法冲击",
        attr_name="intelligence",
        roll_result=roll_result,
        damage=damage,
        backlash=backlash,
        mp_cost=mp_cost,
        applied_status=applied_status,
    )


def _resolve_intimidate(
    enemy: Entity,
    player: Entity,
    enemy_attrs: Attributes,
    player_attrs: Attributes,
    base_difficulty: int,
    roll_fn: Callable[..., dict[str, Any]],
    newly_player_statuses: set[str] | None,
    newly_enemy_statuses: dict[str, set[str]] | None,
) -> _EnemyActionOutcome:
    will_resist = max(0, (player_attrs.will - enemy_attrs.will) // 4)
    effective_difficulty = max(0, base_difficulty + will_resist)
    roll_result = roll_fn(enemy_attrs.will, extra_dice=enemy.extra_dice, difficulty=effective_difficulty)
    outcome = roll_result["outcome"]

    damage = 0
    applied_status: str | None = None
    if outcome == CheckOutcome.CRITICAL_SUCCESS:
        damage = 5
        applied_status = _record_applied_status(
            player,
            StatusEffect(name="震慑", modifier={"strength": -10, "will": -8}, duration=2),
            newly_player_statuses,
        )
    elif outcome in (CheckOutcome.SUCCESS, CheckOutcome.HARD_SUCCESS):
        applied_status = _record_applied_status(
            player,
            StatusEffect(name="震慑", modifier={"strength": -6}, duration=2),
            newly_player_statuses,
        )
    elif outcome == CheckOutcome.CRITICAL_FAILURE:
        enemy_tracker = (
            newly_enemy_statuses.setdefault(enemy.entity_id, set())
            if newly_enemy_statuses is not None
            else None
        )
        applied_status = _record_applied_status(
            enemy,
            StatusEffect(name="士气溃散", modifier={"will": -8}, duration=2),
            enemy_tracker,
        )

    return _EnemyActionOutcome(
        action_label="威慑压迫",
        attr_name="will",
        roll_result=roll_result,
        damage=damage,
        applied_status=applied_status,
    )


def _resolve_guard_recover(
    enemy: Entity,
    _player: Entity,
    enemy_attrs: Attributes,
    _player_attrs: Attributes,
    base_difficulty: int,
    roll_fn: Callable[..., dict[str, Any]],
    _newly_player_statuses: set[str] | None,
    newly_enemy_statuses: dict[str, set[str]] | None,
) -> _EnemyActionOutcome:
    effective_difficulty = max(0, base_difficulty)
    roll_result = roll_fn(enemy_attrs.tolerance, extra_dice=enemy.extra_dice, difficulty=effective_difficulty)
    outcome = roll_result["outcome"]

    healed_hp = 0
    backlash = 0
    applied_status: str | None = None
    if outcome == CheckOutcome.CRITICAL_SUCCESS:
        healed_hp = min(enemy.max_hp - enemy.hp, max(10, enemy_attrs.tolerance // 3))
        enemy.hp += healed_hp
        enemy_tracker = (
            newly_enemy_statuses.setdefault(enemy.entity_id, set())
            if newly_enemy_statuses is not None
            else None
        )
        applied_status = _record_applied_status(
            enemy,
            StatusEffect(name="架势稳固", modifier={"tolerance": 10}, duration=2),
            enemy_tracker,
        )
    elif outcome in (CheckOutcome.SUCCESS, CheckOutcome.HARD_SUCCESS):
        healed_hp = min(enemy.max_hp - enemy.hp, max(6, enemy_attrs.tolerance // 4))
        enemy.hp += healed_hp
    elif outcome == CheckOutcome.CRITICAL_FAILURE:
        backlash = 4

    return _EnemyActionOutcome(
        action_label="重整架势",
        attr_name="tolerance",
        roll_result=roll_result,
        backlash=backlash,
        healed_hp=healed_hp,
        applied_status=applied_status,
    )


IntentResolverFn = Callable[
    [
        Entity,
        Entity,
        Attributes,
        Attributes,
        int,
        Callable[..., dict[str, Any]],
        set[str] | None,
        dict[str, set[str]] | None,
    ],
    _EnemyActionOutcome,
]

ENEMY_INTENT_RESOLVERS: dict[str, IntentResolverFn] = {
    "power_attack": _resolve_power_attack,
    "agile_strike": _resolve_agile_strike,
    "spell_cast": _resolve_spell_cast,
    "intimidate": _resolve_intimidate,
    "guard_recover": _resolve_guard_recover,
}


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
    """执行单个存活敌人的确定性行动回合：遵循上回合预告的 `next_intent`，结算后刷新下回合意图。"""
    enemy_attrs = enemy.get_effective_attributes()
    base_attrs = enemy.attributes
    player_attrs = player.get_effective_attributes()

    # 严格兑现上回合预告意图；仅当施法意图因蓝量不足无法执行时重新决策
    if enemy.next_intent is not None:
        intent_key = enemy.next_intent.action_type
        if intent_key == "spell_cast" and enemy.mp < ENEMY_SPELL_MP_COST:
            intent_key = choose_intent_fn(enemy)
    else:
        intent_key = choose_intent_fn(enemy)

    # 意志或运气被大幅削弱时，提高敌人本回合行动难度
    morale_penalty = 6 if enemy_attrs.will <= base_attrs.will - LOW_MORALE_DROP_THRESHOLD else 0
    fortune_penalty = 4 if enemy_attrs.fortune <= base_attrs.fortune - LOW_FORTUNE_DROP_THRESHOLD else 0
    base_difficulty = difficulty + morale_penalty + fortune_penalty

    resolver = ENEMY_INTENT_RESOLVERS.get(intent_key, _resolve_guard_recover)
    action_out = resolver(
        enemy,
        player,
        enemy_attrs,
        player_attrs,
        base_difficulty,
        roll_fn,
        newly_applied_player_statuses,
        newly_applied_enemy_statuses,
    )

    if action_out.backlash > 0:
        enemy.hp = max(0, enemy.hp - action_out.backlash)
        if enemy.hp == 0:
            enemy.is_alive = False

    final_damage = action_out.damage
    if final_damage > 0:
        if damage_mult < 1.0:
            final_damage = max(1, int(round(final_damage * damage_mult)))
        player.hp = max(0, player.hp - final_damage)
        if player.hp == 0:
            player.is_alive = False

    enemy.next_intent = (
        build_enemy_intent(enemy, player, choose_intent_fn=choose_intent_fn)
        if enemy.is_alive
        else None
    )

    outcome: CheckOutcome = action_out.roll_result["outcome"]
    return {
        "attacker_id": enemy.entity_id,
        "attacker_name": enemy.name,
        "defender_id": player.entity_id,
        "action_type": intent_key,
        "action_label": action_out.action_label,
        "attr_name": action_out.attr_name,
        "mp_cost": action_out.mp_cost,
        "roll": {
            **action_out.roll_result,
            "actor_name": f"{enemy.name}({action_out.action_label})",
            "attr_name": action_out.attr_name,
            "outcome": outcome.value,
        },
        "damage": final_damage,
        "backlash_damage": action_out.backlash,
        "healed_hp": action_out.healed_hp,
        "applied_status": action_out.applied_status,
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
    ordered_enemies = sorted(
        enemies,
        key=lambda enemy: enemy.get_effective_attributes().dexterity,
        reverse=True,
    )
    for enemy in ordered_enemies:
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


# ---------------------------------------------------------------------------
# 技能连携纯规则（detonate / echo / sustain）
# ---------------------------------------------------------------------------

def apply_offensive_skill_synergy(
    attacker: Entity,
    defender: Entity,
    skill: Skill | None,
) -> tuple[float, int, dict[str, Any] | None]:
    """计算敌方目标技能的连携收益（返回：伤害倍率, 难度修正, 触发说明）。

    设计说明：
    - `detonate`（引爆）：目标身上每有 1 个减益印记即可提升伤害倍率并返还 MP，鼓励先铺垫再终结。
    - `echo`（追击）：上回合施放过其他技能时触发增伤，并缩短其余技能 1 回合冷却以促进多技能轮转。
    """
    if skill is None:
        return 1.0, 0, None

    negative_effects = [
        effect
        for effect in defender.status_effects
        if any(value < 0 for value in effect.modifier.values())
    ]
    if skill.synergy_role == "detonate" and len(negative_effects) >= 1:
        damage_multiplier = 1.5 + 0.2 * (len(negative_effects) - 1)
        mp_refund = min(attacker.max_mp - attacker.mp, 4)
        attacker.mp += mp_refund
        return (
            damage_multiplier,
            -8,
            {
                "role": "detonate",
                "label": f"连携引爆 ×{damage_multiplier:.1f}",
                "mp_refund": mp_refund,
                "detail": (
                    f"引爆目标 {len(negative_effects)} 个减益印记，"
                    f"伤害×{damage_multiplier:.1f}、难度-8、返还 {mp_refund} MP"
                ),
            },
        )

    if (
        skill.synergy_role == "echo"
        and attacker.last_skill_id
        and attacker.last_skill_id != skill.skill_id
    ):
        for other_skill in attacker.skills:
            if other_skill.skill_id != skill.skill_id and other_skill.current_cooldown > 0:
                other_skill.current_cooldown = max(0, other_skill.current_cooldown - 1)
        return (
            1.35,
            0,
            {
                "role": "echo",
                "label": "连携追击 ×1.35",
                "mp_refund": 0,
                "detail": "承接上回合技能：耗蓝减半、伤害+35%、其他技能冷却-1",
            },
        )

    return 1.0, 0, None


def apply_sustain_skill_synergy(
    player: Entity,
    skill: Skill,
    *,
    in_combat: bool,
) -> dict[str, Any] | None:
    """计算自身续航技能 (`sustain`) 的共鸣增幅连携：返还 MP 并延长已有正面增益 1 回合。"""
    if not in_combat or skill.synergy_role != "sustain":
        return None
    has_positive_buff = any(
        any(value > 0 for value in effect.modifier.values())
        for effect in player.status_effects
    )
    switched_from_other = bool(player.last_skill_id and player.last_skill_id != skill.skill_id)
    if not (has_positive_buff or switched_from_other):
        return None

    mp_refund = min(player.max_mp - player.mp, 6)
    player.mp += mp_refund
    for effect in player.status_effects:
        if any(value > 0 for value in effect.modifier.values()):
            effect.duration = min(6, effect.duration + 1)
    return {
        "role": "sustain",
        "label": "共鸣增幅",
        "mp_refund": mp_refund,
        "detail": f"额外恢复 +{mp_refund} MP 并延长已有正面增益 1 回合",
    }
