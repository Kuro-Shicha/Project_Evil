from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.dice import CheckOutcome, roll_check
from app.core.models import EventType, Item, NodeEvent, PlacedItem, StatusEffect
from app.database.store import GameStore
from app.services.game_services import GameService, SPELL_MP_COST


def _make_service(tmp_path: Path) -> tuple[GameStore, GameService]:
    db_path = tmp_path / "rules_game.db"
    store = GameStore(f"sqlite:///{db_path.as_posix()}")
    svc = GameService(store, llm_provider=None)
    return store, svc


def test_critical_failure_rate_is_reasonable_for_low_attribute():
    # 属性 30、难度 10 时，roll=55 应是普通失败而非大失败
    class _Roll55:
        def randint(self, a: int, b: int) -> int:
            return 55

    res = roll_check(30, difficulty=10, rng=_Roll55())  # type: ignore[arg-type]
    assert res["outcome"] == CheckOutcome.FAILURE

    class _Roll96:
        def randint(self, a: int, b: int) -> int:
            return 96

    res_cf = roll_check(80, difficulty=0, rng=_Roll96())  # type: ignore[arg-type]
    assert res_cf["outcome"] == CheckOutcome.CRITICAL_FAILURE


def test_attack_rejects_non_combat_attrs_and_intelligence_consumes_mp(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    # 移动到阴暗山洞触发与洞穴哥布林的战斗
    for nid in ("node_1", "node_2"):
        node = store.get_node(nid)
        assert node is not None
        node.event_resolved = True
        store.save_node(node)
        if nid == "node_1":
            svc.move_to("node_2")
    svc.move_to("node_3")

    # 严禁用运气或耐受发动攻击
    with pytest.raises(ValueError, match="战斗攻击仅支持"):
        svc.attack("player_1", "enemy_goblin", attr_name="fortune")
    with pytest.raises(ValueError, match="战斗攻击仅支持"):
        svc.attack("player_1", "enemy_goblin", attr_name="tolerance")

    # 智力法术攻击消耗 10 MP
    player_before = store.get_entity("player_1")
    assert player_before is not None
    mp_before = player_before.mp

    res = svc.attack("player_1", "enemy_goblin", attr_name="intelligence")
    assert res["mp_cost"] == SPELL_MP_COST
    assert res["attacker_mp"] == mp_before - SPELL_MP_COST

    # MP 不足时拒绝施放法术攻击
    player_low = store.get_entity("player_1")
    assert player_low is not None
    player_low.mp = SPELL_MP_COST - 1
    store.save_entity(player_low)
    with pytest.raises(ValueError, match="魔力不足"):
        svc.attack("player_1", "enemy_goblin", attr_name="intelligence")


def test_attribute_check_overrides_llm_risk_level_deterministically(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    # 构造一个难度 12 的遭遇节点
    n1 = store.get_node("node_1")
    assert n1 is not None
    n1.difficulty = 12
    n1.event_resolved = False
    n1.active_event = NodeEvent(
        event_id="evt_trap",
        event_type=EventType.ENCOUNTER,
        title="高危机关",
        description="致命陷阱",
        resolved=False,
    )
    store.save_node(n1)

    # 即使调用方试图传入 risk_level="low"，规则引擎仍按难度强制裁定为 high
    with patch(
        "app.services.game_services.roll_check",
        return_value={
            "attr_value": 40,
            "difficulty": 12,
            "base_roll": 70,
            "extra_dice": [],
            "extra_rolls": [],
            "combos": [],
            "combo_bonus": 0,
            "final_value": 82,
            "outcome": CheckOutcome.FAILURE,
        },
    ):
        res = svc.attribute_check("strength", risk_level="low")
    assert res["risk_level"] == "high"
    assert res["hp_delta"] == -15


def test_status_effects_decay_outside_combat(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    player = store.get_entity("player_1")
    assert player is not None
    player.status_effects = [StatusEffect(name="轻伤", modifier={"strength": -10}, duration=2)]
    store.save_entity(player)

    n1 = store.get_node("node_1")
    assert n1 is not None
    n1.event_resolved = True
    store.save_node(n1)

    # 移动一次：持续回合 2 -> 1
    svc.move_to("node_2")
    p1 = store.get_entity("player_1")
    assert p1 is not None
    assert len(p1.status_effects) == 1
    assert p1.status_effects[0].duration == 1

    # 非战斗遭遇检定一次：持续回合 1 -> 0 自动清除
    n2 = store.get_node("node_2")
    assert n2 is not None
    n2.event_resolved = False
    n2.active_event = NodeEvent(
        event_id="evt_enc",
        event_type=EventType.ENCOUNTER,
        title="毒藤",
        description="清理毒藤",
        resolved=False,
    )
    store.save_node(n2)

    with patch(
        "app.services.game_services.roll_check",
        return_value={
            "attr_value": 45,
            "difficulty": 5,
            "base_roll": 20,
            "extra_dice": [],
            "extra_rolls": [],
            "combos": [],
            "combo_bonus": 0,
            "final_value": 25,
            "outcome": CheckOutcome.SUCCESS,
        },
    ):
        svc.attribute_check("strength")

    p2 = store.get_entity("player_1")
    assert p2 is not None
    assert all(ef.name != "轻伤" for ef in p2.status_effects)


def test_defeating_boss_triggers_victory_and_blocks_further_actions(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    # 直接将当前位置切到 Boss 节点 node_6，把 Boss 血量压到 1
    n6 = store.get_node("node_6")
    boss = store.get_entity("enemy_boss")
    assert n6 is not None and boss is not None
    n6.visited = True
    n6.event_resolved = False
    n6.active_event = NodeEvent(
        event_id="evt_boss",
        event_type=EventType.COMBAT,
        title="首领决战",
        description="对抗哥布林首领",
        resolved=False,
    )
    store.save_node(n6)
    boss.hp = 1
    store.save_entity(boss)
    world = store.get_world()
    assert world is not None
    store.save_world(
        version=world["version"],
        action_count=world["action_count"],
        current_node_id="node_6",
        meta=world["meta"],
    )

    with (
        patch.object(svc, "_choose_enemy_intent", return_value="power_attack"),
        patch(
            "app.services.game_services.roll_check",
            return_value={
                "attr_value": 50,
                "difficulty": 15,
                "base_roll": 10,
                "extra_dice": [],
                "extra_rolls": [],
                "combos": [],
                "combo_bonus": 0,
                "final_value": 25,
                "outcome": CheckOutcome.SUCCESS,
            },
        ),
    ):
        res = svc.attack("player_1", "enemy_boss", attr_name="strength")

    assert res["victory"] is True
    snap = svc.get_snapshot()
    assert snap["game_status"] == "victory"
    assert snap["can_move"] is False
    assert any(ev["event_type"] == "game_victory" for ev in store.list_events(limit=50))

    with pytest.raises(ValueError, match="通关胜利"):
        svc.move_to("node_3")


def test_use_item_and_lock_key_and_talk_npc(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    # 1. NPC 对话成功（起点酒馆的酒馆老板）
    talk_res = svc.talk_npc("npc_innkeeper", topic="去哪找哥布林首领？")
    assert talk_res["npc_name"] == "老汤姆（酒馆老板）"
    assert "哥布林祭坛" in talk_res["dialogue_hint"]

    # 2. 消耗品使用回复 HP/MP，常驻装备不可主动使用
    player = store.get_entity("player_1")
    assert player is not None
    player.hp = 50
    player.mp = 20
    potion = Item(
        item_id="item_potion",
        name="治疗药水",
        item_type="consumable",
        heal_hp=25,
        heal_mp=15,
        width=1,
        height=1,
    )
    sword = Item(
        item_id="item_sword",
        name="铁剑",
        item_type="gear",
        modifiers={"strength": 5},
        width=1,
        height=2,
    )
    key = Item(
        item_id="item_key",
        name="铁锈钥匙",
        item_type="key",
        key_tag="forest_gate_key",
        width=1,
        height=1,
    )
    player.inventory.items = [
        PlacedItem(item=potion, x=0, y=0),
        PlacedItem(item=sword, x=1, y=0),
    ]
    store.save_entity(player)

    use_res = svc.use_item("item_potion")
    assert use_res["healed_hp"] == 25
    assert use_res["healed_mp"] == 15
    assert use_res["hp"] == 75
    assert use_res["mp"] == 35

    with pytest.raises(ValueError, match="常驻装备"):
        svc.use_item("item_sword")

    # 3. 没钥匙开不了门 / 有钥匙可解锁并进入
    n1 = store.get_node("node_1")
    n2 = store.get_node("node_2")
    assert n1 is not None and n2 is not None
    n1.event_resolved = True
    n2.is_locked = True
    n2.required_key = "forest_gate_key"
    store.save_node(n1)
    store.save_node(n2)

    with pytest.raises(ValueError, match="已上锁"):
        svc.move_to("node_2")
    with pytest.raises(ValueError, match="缺少钥匙"):
        svc.unlock_target("node_2")

    # 放入匹配钥匙后开锁成功并消耗钥匙
    player2 = store.get_entity("player_1")
    assert player2 is not None
    player2.inventory.items.append(PlacedItem(item=key, x=3, y=0))
    store.save_entity(player2)

    unlock_res = svc.unlock_target("node_2")
    assert unlock_res["target_node_id"] == "node_2"
    assert unlock_res["used_key_name"] == "铁锈钥匙"

    move_res = svc.move_to("node_2")
    assert move_res["current_node"]["node_id"] == "node_2"

    # 4. 死人不能对话
    n2_now = store.get_node("node_2")
    goblin = store.get_entity("enemy_goblin")
    assert n2_now is not None and goblin is not None
    goblin.is_alive = False
    goblin.hp = 0
    store.save_entity(goblin)
    n2_now.enemy_ids = ["enemy_goblin"]
    store.save_node(n2_now)

    with pytest.raises(ValueError, match="已经死亡"):
        svc.talk_npc("enemy_goblin")


def test_enemy_multi_intent_and_debuff_payoff(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    player = store.get_entity("player_1")
    goblin = store.get_entity("enemy_goblin")
    assert player is not None and goblin is not None

    # 1. 削弱敌人敏捷会直接降低玩家攻击的闪避难度修正
    ev_before = svc._compute_evasion_modifier(player, goblin)
    goblin.status_effects = [StatusEffect(name="致盲", modifier={"dexterity": -15}, duration=3)]
    ev_after = svc._compute_evasion_modifier(player, goblin)
    assert ev_after < ev_before

    # 2. 敌人拥有多样意图（法术消耗敌人 MP、威慑施加减益、重整架势回血）
    goblin.status_effects = []
    goblin.mp = 20
    goblin.hp = 30
    with (
        patch.object(svc, "_choose_enemy_intent", return_value="spell_cast"),
        patch(
            "app.services.game_services.roll_check",
            return_value={
                "attr_value": 30,
                "difficulty": 5,
                "base_roll": 20,
                "extra_dice": [],
                "extra_rolls": [],
                "combos": [],
                "combo_bonus": 0,
                "final_value": 25,
                "outcome": CheckOutcome.SUCCESS,
            },
        ),
    ):
        turn_spell = svc._resolve_enemy_attack(goblin, player, difficulty=5)
    assert turn_spell["action_type"] == "spell_cast"
    assert turn_spell["attr_name"] == "intelligence"
    assert turn_spell["mp_cost"] == 10
    assert turn_spell["enemy_mp"] == 10
    assert turn_spell["damage"] > 0

    with (
        patch.object(svc, "_choose_enemy_intent", return_value="intimidate"),
        patch(
            "app.services.game_services.roll_check",
            return_value={
                "attr_value": 35,
                "difficulty": 5,
                "base_roll": 15,
                "extra_dice": [],
                "extra_rolls": [],
                "combos": [],
                "combo_bonus": 0,
                "final_value": 20,
                "outcome": CheckOutcome.SUCCESS,
            },
        ),
    ):
        turn_intim = svc._resolve_enemy_attack(goblin, player, difficulty=5)
    assert turn_intim["action_type"] == "intimidate"
    assert turn_intim["attr_name"] == "will"
    assert turn_intim["applied_status"] == "震慑"

    # 3. 削弱敌人意志与运气时，敌人行动会受到确定性难度惩罚（+6 士气惩罚 +4 厄运惩罚）
    goblin.status_effects = [
        StatusEffect(name="动摇", modifier={"will": -12, "fortune": -10}, duration=2)
    ]
    recorded_diffs: list[int] = []

    def _spy_roll(attr_val, extra_dice=None, difficulty=0):
        recorded_diffs.append(difficulty)
        return {
            "attr_value": attr_val,
            "difficulty": difficulty,
            "base_roll": 80,
            "extra_dice": extra_dice or [],
            "extra_rolls": [],
            "combos": [],
            "combo_bonus": 0,
            "final_value": 80 + difficulty,
            "outcome": CheckOutcome.FAILURE,
        }

    with (
        patch.object(svc, "_choose_enemy_intent", return_value="intimidate"),
        patch("app.services.game_services.roll_check", side_effect=_spy_roll),
    ):
        svc._resolve_enemy_attack(goblin, player, difficulty=5)
    assert recorded_diffs and recorded_diffs[0] >= 15


def test_mp_skills_work_in_and_out_of_combat(tmp_path: Path):
    from app.core.models import MAX_PLAYER_SKILLS, Skill

    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    # 1. 开局自动携带 1 个初始技能，且不能释放未习得的技能
    player = store.get_entity("player_1")
    assert player is not None
    assert len(player.skills) == 1
    with pytest.raises(ValueError, match="尚未习得"):
        svc.cast_skill("不存在的神技")

    # 2. 习得自定义治愈技能与破甲攻击技能，验证战斗外自疗 + 净化
    heal_skill = Skill(
        skill_id="sk_heal",
        name="凝神愈伤",
        description="引导魔力疗伤",
        attr_name="will",
        mp_cost=15,
        target_type="self",
        effect_type="heal",
        heal_amount=22,
    )
    slash_skill = Skill(
        skill_id="sk_slash",
        name="裂甲重劈",
        description="破甲重击",
        attr_name="strength",
        mp_cost=10,
        target_type="enemy",
        effect_type="debuff_attack",
        damage_bonus=6,
        status_name="破甲",
        status_modifier={"tolerance": -12},
        status_duration=3,
    )
    player.skills = [heal_skill, slash_skill]
    player.hp = 40
    player.mp = 50
    player.status_effects = [StatusEffect(name="轻伤", modifier={"strength": -10}, duration=3)]
    store.save_entity(player)

    with patch(
        "app.services.game_services.roll_check",
        return_value={
            "attr_value": 35,
            "difficulty": 0,
            "base_roll": 20,
            "extra_dice": [],
            "extra_rolls": [],
            "combos": [],
            "combo_bonus": 0,
            "final_value": 20,
            "outcome": CheckOutcome.SUCCESS,
        },
    ):
        heal_res = svc.cast_skill("凝神愈伤")
    assert heal_res["mp_cost"] == 15
    assert heal_res["player_mp"] == 35
    assert heal_res["healed_hp"] > 0
    assert heal_res["cleansed_status"] == "轻伤"

    # 3. 战斗中释放【裂甲重劈】：消耗 10 MP、造成伤害并给敌人施加【破甲】
    for nid in ("node_1", "node_2"):
        node = store.get_node(nid)
        assert node is not None
        node.event_resolved = True
        store.save_node(node)
        if nid == "node_1":
            svc.move_to("node_2")
    svc.move_to("node_3")

    with (
        patch.object(svc, "_choose_enemy_intent", return_value="power_attack"),
        patch(
            "app.services.game_services.roll_check",
            return_value={
                "attr_value": 45,
                "difficulty": 10,
                "base_roll": 15,
                "extra_dice": [],
                "extra_rolls": [],
                "combos": [],
                "combo_bonus": 0,
                "final_value": 25,
                "outcome": CheckOutcome.SUCCESS,
            },
        ),
    ):
        slash_res = svc.cast_skill("sk_slash", target_id="enemy_goblin")
    assert slash_res["mp_cost"] == 10
    assert slash_res["damage"] > 0
    assert slash_res["applied_effect"]["name"] == "破甲"
    goblin_after = store.get_entity("enemy_goblin")
    assert goblin_after is not None
    assert any(ef.name == "破甲" for ef in goblin_after.status_effects)

    # 4. MP 不足时拒绝施放技能
    p_low = store.get_entity("player_1")
    assert p_low is not None
    p_low.mp = 5
    store.save_entity(p_low)
    with pytest.raises(ValueError, match="魔力不足"):
        svc.cast_skill("sk_slash", target_id="enemy_goblin")

    # 5. 角色最多保存 4 个技能：满 4 个后新领悟技能进入 pending_skills，需替换才能习得
    p_full = store.get_entity("player_1")
    assert p_full is not None
    while len(p_full.skills) < MAX_PLAYER_SKILLS:
        idx = len(p_full.skills)
        p_full.skills.append(
            Skill(
                skill_id=f"sk_extra_{idx}",
                name=f"测试技能{idx}",
                attr_name="dexterity",
                mp_cost=10,
            )
        )
    store.save_entity(p_full)

    # 在遭遇事件大成功触发领悟新技能 -> 进入 pending_skills
    n1 = store.get_node("node_1")
    assert n1 is not None
    n1.event_resolved = False
    n1.active_event = NodeEvent(
        event_id="evt_skill_test",
        event_type=EventType.ENCOUNTER,
        title="古籍铭文",
        description="研读铭文",
        resolved=False,
    )
    store.save_node(n1)
    w = store.get_world()
    assert w is not None
    store.save_world(version=w["version"], action_count=w["action_count"], current_node_id="node_1", meta=w["meta"])

    with patch(
        "app.services.game_services.roll_check",
        return_value={
            "attr_value": 45,
            "difficulty": 0,
            "base_roll": 2,
            "extra_dice": [],
            "extra_rolls": [],
            "combos": [],
            "combo_bonus": 0,
            "final_value": 2,
            "outcome": CheckOutcome.CRITICAL_SUCCESS,
        },
    ):
        enc_res = svc.attribute_check("intelligence")

    assert enc_res["learned_skill"] is None
    assert enc_res["pending_skill"] is not None
    new_sid = enc_res["pending_skill"]["skill_id"]

    # 未指定替换对象时拒绝直接习得
    with pytest.raises(ValueError, match="技能栏已满"):
        svc.learn_pending_skill(new_sid)

    # 指定替换旧技能后成功习得，总数仍严格为 4
    snap_after = svc.learn_pending_skill(new_sid, replace_skill_id="sk_heal")
    assert len(snap_after["player"]["skills"]) == MAX_PLAYER_SKILLS
    assert any(s["skill_id"] == new_sid for s in snap_after["player"]["skills"])
    assert snap_after["player"]["pending_skills"] == []
