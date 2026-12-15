"""纯领域规则层（app.services.rules）独立单元测试：零数据库依赖，直接验证可复现规则。"""

import pytest

from app.core.dice import CheckOutcome
from app.core.models import (
    Attributes,
    Entity,
    EventType,
    MapNode,
    NodeEvent,
    NodeType,
    Skill,
    StatusEffect,
)
from app.services.rules.combat_rules import (
    ENEMY_INTENT_BUILDERS,
    ENEMY_INTENT_RESOLVERS,
    apply_offensive_skill_synergy,
    apply_sustain_skill_synergy,
    build_enemy_intent,
    compute_evasion_modifier,
    resolve_enemy_attack,
    split_initiative,
)
from app.services.rules.entity_rules import (
    apply_status_effect,
    check_stress_threshold,
    cleanse_first_negative_status,
    ensure_game_active,
    get_move_lock_reason,
    reset_combat_skill_state,
    tick_skill_cooldowns,
    tick_status_effects,
)
from app.services.rules.node_rules import (
    build_random_enemy,
    fallback_relic_items,
)


def _make_entity(entity_id: str = "player_1", is_player: bool = True, **attr_overrides) -> Entity:
    attrs = {"strength": 45, "dexterity": 45, "intelligence": 40, "fortune": 40, "will": 45, "tolerance": 45}
    attrs.update(attr_overrides)
    return Entity(
        entity_id=entity_id,
        name="测试勇者" if is_player else "测试敌人",
        is_player=is_player,
        attributes=Attributes(**attrs),
        hp=100,
        max_hp=100,
        mp=50,
        max_mp=50,
        is_alive=True,
    )


def test_entity_rules_status_cooldown_and_stress_reproducible():
    player = _make_entity()
    apply_status_effect(player, StatusEffect(name="中毒", modifier={"tolerance": -6}, duration=2))
    apply_status_effect(player, StatusEffect(name="鼓舞", modifier={"strength": 6}, duration=1))

    assert cleanse_first_negative_status(player) == "中毒"
    assert [e.name for e in player.status_effects] == ["鼓舞"]

    tick_status_effects(player)
    assert player.status_effects == []

    sk1 = Skill(skill_id="s1", name="重斩", attr_name="strength", mp_cost=8, cooldown=2, current_cooldown=2)
    sk2 = Skill(skill_id="s2", name="破甲", attr_name="dexterity", mp_cost=6, cooldown=1, current_cooldown=1)
    player.skills = [sk1, sk2]
    tick_skill_cooldowns(player, skip_skill_id="s1")
    assert sk1.current_cooldown == 2
    assert sk2.current_cooldown == 0

    reset_combat_skill_state(player)
    assert sk1.current_cooldown == 0 and player.last_skill_id is None

    # 压力满 100 触发确定性心智检定（大成功→顿悟）
    player.stress = player.max_stress
    res = check_stress_threshold(
        player,
        roll_fn=lambda *_a, **_kw: {"outcome": CheckOutcome.CRITICAL_SUCCESS, "final_value": 5, "base_roll": 5},
    )
    assert res is not None and res["kind"] == "virtue" and player.stress == 0

    # 失败→崩溃
    player.stress = player.max_stress
    res2 = check_stress_threshold(
        player,
        roll_fn=lambda *_a, **_kw: {"outcome": CheckOutcome.FAILURE, "final_value": 80, "base_roll": 80},
    )
    assert res2 is not None and res2["kind"] == "affliction" and player.stress == 70

    with pytest.raises(ValueError):
        ensure_game_active({"meta": {"game_status": "victory"}}, player)


def test_combat_rules_intent_evasion_and_enemy_turn_reproducible():
    player = _make_entity("player_1", is_player=True, dexterity=50, tolerance=40)
    fast_enemy = _make_entity("e_fast", is_player=False, dexterity=65, strength=50)
    slow_enemy = _make_entity("e_slow", is_player=False, dexterity=35, strength=40)

    faster, slower, order = split_initiative(player, [slow_enemy, fast_enemy])
    assert [e.entity_id for e in faster] == ["e_fast"]
    assert [e.entity_id for e in slower] == ["e_slow"]
    assert order == [fast_enemy.name, player.name, slow_enemy.name]

    assert compute_evasion_modifier(slow_enemy, player) > 0
    intent = build_enemy_intent(fast_enemy, player, choose_intent_fn=lambda _e: "power_attack")
    assert intent.action_type == "power_attack" and intent.estimated_damage > 0
    fast_enemy.next_intent = intent

    turn = resolve_enemy_attack(
        fast_enemy,
        player,
        difficulty=5,
        damage_mult=0.5,
        roll_fn=lambda *_a, **_kw: {"outcome": CheckOutcome.SUCCESS, "final_value": 20, "base_roll": 20},
        choose_intent_fn=lambda _e: "power_attack",
    )
    assert turn["damage"] > 0
    assert player.hp == 100 - turn["damage"]
    assert fast_enemy.next_intent is not None


def test_node_rules_enemy_scaling_and_move_lock():
    normal_node = MapNode(node_id="n1", node_name="林道", node_type=NodeType.COMBAT, difficulty=6)
    boss_node = MapNode(node_id="n_boss", node_name="深渊王座", node_type=NodeType.COMBAT, difficulty=12, is_boss_node=True)

    normal_enemy = build_random_enemy(normal_node, genre="暗黑奇幻", enemy_strength=1.0)
    boss_enemy = build_random_enemy(boss_node, genre="暗黑奇幻", enemy_strength=1.0)
    assert boss_enemy.max_hp > normal_enemy.max_hp
    assert len(fallback_relic_items(3, "赛博朋克")) == 3

    normal_node.enemy_ids = [normal_enemy.entity_id]
    normal_node.active_event = NodeEvent(
        event_id="evt_1", event_type=EventType.COMBAT, title="伏击", description="敌人袭来"
    )
    assert get_move_lock_reason(normal_node, {normal_enemy.entity_id: normal_enemy}) is not None
    normal_enemy.is_alive = False
    assert get_move_lock_reason(normal_node, {normal_enemy.entity_id: normal_enemy}) is None


def test_combat_rules_ocp_registries_and_skill_synergies():
    # OCP 不变量：每个敌人意图构建器与结算器一一对应
    assert set(ENEMY_INTENT_BUILDERS.keys()) == set(ENEMY_INTENT_RESOLVERS.keys())

    attacker = _make_entity("player_1", is_player=True)
    attacker.mp = 20
    defender = _make_entity("e1", is_player=False)
    apply_status_effect(defender, StatusEffect(name="破甲", modifier={"tolerance": -8}, duration=2))

    detonate_skill = Skill(
        skill_id="sk_det", name="裁决引爆", attr_name="strength", mp_cost=10, synergy_role="detonate"
    )
    mult, diff_bonus, trig = apply_offensive_skill_synergy(attacker, defender, detonate_skill)
    assert mult == 1.5 and diff_bonus == -8 and trig is not None and trig["role"] == "detonate"
    assert attacker.mp == 24

    echo_skill = Skill(
        skill_id="sk_echo", name="迅影追击", attr_name="dexterity", mp_cost=8, synergy_role="echo"
    )
    other_skill = Skill(
        skill_id="sk_setup", name="破甲刺", attr_name="strength", mp_cost=6, cooldown=2, current_cooldown=2
    )
    attacker.skills = [other_skill, echo_skill]
    attacker.last_skill_id = "sk_setup"
    mult2, diff_bonus2, trig2 = apply_offensive_skill_synergy(attacker, defender, echo_skill)
    assert mult2 == 1.35 and diff_bonus2 == 0 and trig2 is not None and trig2["role"] == "echo"
    assert other_skill.current_cooldown == 1

    sustain_skill = Skill(
        skill_id="sk_sus", name="圣愈共鸣", attr_name="will", mp_cost=8, target_type="self", synergy_role="sustain"
    )
    apply_status_effect(attacker, StatusEffect(name="专注", modifier={"will": 8}, duration=2))
    trig3 = apply_sustain_skill_synergy(attacker, sustain_skill, in_combat=True)
    assert trig3 is not None and trig3["role"] == "sustain"
    assert attacker.status_effects[0].duration == 3

