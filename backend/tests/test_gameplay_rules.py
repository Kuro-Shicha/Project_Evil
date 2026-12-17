from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.dice import CheckOutcome, roll_check
from app.core.models import (
    EventType,
    Item,
    MapNode,
    NodeEvent,
    NodeType,
    PlacedItem,
    StatusEffect,
)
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

    goblin.next_intent = None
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

    # 4. MP 不足时拒绝施放技能（测试未在冷却中的治愈技能）
    p_low = store.get_entity("player_1")
    assert p_low is not None
    p_low.mp = 5
    store.save_entity(p_low)
    with pytest.raises(ValueError, match="魔力不足"):
        svc.cast_skill("sk_heal")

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


def test_polyomino_item_shapes_interlock_and_4way_rotation(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    # L 形战斧：占据 (0,0), (0,1), (1,1)，空缺凹槽在 (1,0)
    l_axe = Item(
        item_id="item_l_axe",
        name="弯柄战斧",
        rarity="rare",
        shape=[[1, 0], [1, 1]],
        modifiers={"strength": 6},
    )
    # 1x1 药瓶正好可以嵌入 L 形战斧的 (1,0) 凹槽！
    gem = Item(
        item_id="item_gem",
        name="红宝石",
        rarity="common",
        shape=[[1]],
        modifiers={"fortune": 3},
    )
    player = store.get_entity("player_1")
    assert player is not None
    player.inventory.pending_loot = [l_axe, gem]
    store.save_entity(player)

    # 放入 L 形战斧在 (0, 0)
    svc.loot_place_item("item_l_axe", x=0, y=0, rotation=0)
    # 将 1x1 宝石精准嵌入 L 形的空缺凹槽 (1, 0) —— 必须成功！
    svc.loot_place_item("item_gem", x=1, y=0, rotation=0)

    # 旋转 L 形战斧到 rotation=1（顺时针90°：[[1,1],[1,0]]，会占据 (1,0) 与宝石冲突）应被拦截
    with pytest.raises(ValueError, match="重叠"):
        svc.move_inventory_item("item_l_axe", x=0, y=0, rotation=1)

    # 将 L 形战斧移动到 (2, 0) 并旋转到 rotation=2（180°：[[1,1],[0,1]]）成功
    snap = svc.move_inventory_item("item_l_axe", x=2, y=0, rotation=2)
    placed_axe = next(
        p for p in snap["player"]["inventory"]["items"] if p["item"]["item_id"] == "item_l_axe"
    )
    assert placed_axe["rotation"] == 2
    assert placed_axe["x"] == 2 and placed_axe["y"] == 0
    store.engine.dispose()


def test_direct_combat_api_persists_minimal_combat_log(tmp_path: Path):
    from app.api import game as game_api

    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")
    for nid in ("node_1", "node_2"):
        node = store.get_node(nid)
        assert node is not None
        node.event_resolved = True
        store.save_node(node)
        if nid == "node_1":
            svc.move_to("node_2")
    svc.move_to("node_3")

    with (
        patch.object(game_api, "service", svc),
        patch.object(game_api, "store", store),
        patch.object(svc, "_choose_enemy_intent", return_value="power_attack"),
        patch(
            "app.services.game_services.roll_check",
            return_value={
                "attr_value": 45,
                "difficulty": 5,
                "base_roll": 18,
                "extra_dice": [],
                "extra_rolls": [],
                "combos": [],
                "combo_bonus": 0,
                "final_value": 23,
                "outcome": CheckOutcome.SUCCESS,
            },
        ),
    ):
        resp = game_api.combat_attack(
            game_api.CombatAttackRequest(target_id="enemy_goblin", attr_name="strength")
        )

    assert resp["result"]["damage"] > 0
    assert len(resp["rolls"]) >= 1
    assert len(resp["state_changes"]) >= 1
    assert resp["combat_log"]["role"] == "combat"
    assert "力量攻击" in resp["combat_log"]["text"]

    history = store.list_narrative_logs()
    assert any(h["role"] == "combat" and h["text"] == resp["combat_log"]["text"] for h in history)
    store.engine.dispose()


def test_sort_inventory_packs_by_size_desc_and_is_deterministic(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    axe = Item(item_id="item_a", name="弯柄战斧", rarity="rare", shape=[[1, 0], [1, 1]])
    bar = Item(item_id="item_b", name="短铁条", shape=[[1, 1]])
    gem = Item(item_id="item_c", name="红宝石", shape=[[1]])
    player = store.get_entity("player_1")
    assert player is not None
    player.inventory.items = [
        PlacedItem(item=axe, x=4, y=3),
        PlacedItem(item=bar, x=0, y=4),
        PlacedItem(item=gem, x=5, y=0),
    ]
    store.save_entity(player)

    snap = svc.sort_inventory()
    items = {p["item"]["item_id"]: p for p in snap["player"]["inventory"]["items"]}
    assert len(items) == 3
    # 占格数降序 first-fit：3格斧头锚定左上，2格铁条嵌入其凹槽行，1格宝石随后
    assert (items["item_a"]["x"], items["item_a"]["y"]) == (0, 0)
    assert (items["item_b"]["x"], items["item_b"]["y"]) == (1, 0)
    assert (items["item_c"]["x"], items["item_c"]["y"]) == (3, 0)

    occupied: set[tuple[int, int]] = set()
    for p in snap["player"]["inventory"]["items"]:
        it = Item(**p["item"])
        for dx, dy in it.get_cells(p["rotation"]):
            cell = (p["x"] + dx, p["y"] + dy)
            assert cell not in occupied
            occupied.add(cell)
    assert len(occupied) == 6

    # 幂等：再次整理布局不变
    snap2 = svc.sort_inventory()
    items2 = {p["item"]["item_id"]: p for p in snap2["player"]["inventory"]["items"]}
    for iid, p in items.items():
        assert (items2[iid]["x"], items2[iid]["y"], items2[iid]["rotation"]) == (
            p["x"], p["y"], p["rotation"]
        )

    # 单件物品不产生无意义的版本提交
    svc.delete_inventory_item("item_b")
    svc.delete_inventory_item("item_c")
    before = svc.get_snapshot()["world"]["version"]
    svc.sort_inventory()
    assert svc.get_snapshot()["world"]["version"] == before
    store.engine.dispose()


def test_item_pixel_icon_validated_clamped_and_fallback():
    from app.core.pixel_icons import pick_fallback_icon, sanitize_icon

    # 无图标旧物品：按名称关键词回退（斧→blade，钥匙→key）
    axe = Item(item_id="i1", name="缺口战斧", shape=[[1]])
    assert axe.icon == pick_fallback_icon("缺口战斧")
    key = Item(item_id="i2", name="旧铜钥匙", item_type="key", key_tag="gate", shape=[[1]])
    assert key.icon == pick_fallback_icon("旧铜钥匙", item_type="key", key_tag="gate")

    # 合法自定义图标原样保留
    custom = [[0] * 8 for _ in range(8)]
    for i in range(4):
        custom[i][i] = 3
    kept = Item(item_id="i3", name="奇异核心", shape=[[1]], icon=custom)
    assert kept.icon == custom

    # 越界色值钳位到 0-6，尺寸补齐到 8×8
    dirty = [[9, 9, 9, 9]]
    fixed = sanitize_icon(dirty, name="奇异核心")
    assert len(fixed) == 8 and all(len(r) == 8 for r in fixed)
    assert fixed[0][:4] == [6, 6, 6, 6]

    # 过空/非法输入回退兜底库
    assert sanitize_icon([[0, 0], [0, 1]], name="锈铁枪") == pick_fallback_icon("锈铁枪")
    assert sanitize_icon("not-a-matrix", name="锈铁枪") == pick_fallback_icon("锈铁枪")


def test_item_icon_compact_string_encoding():
    from app.core.item_generator import _sanitize_item
    from app.core.pixel_icons import sanitize_icon

    solid = [[1] * 8 for _ in range(8)]
    # 64 字符串 / 8 行字符串 / 带换行分隔均可解析
    assert sanitize_icon("1" * 64, name="x") == solid
    assert sanitize_icon(["11111111"] * 8, name="x") == solid
    assert sanitize_icon("11111111\n" * 8, name="x") == solid
    # 非数字字符按透明处理，长度不足补 0
    parsed = sanitize_icon("3333" + "0" * 60, name="x")
    assert parsed[0][:4] == [3, 3, 3, 3]

    # 生成器端到端：字符串图标经钳位后落到 Item 上
    it = _sanitize_item({"name": "锈铁枪", "icon": "3" * 64}, "common")
    assert it.icon == [[3] * 8 for _ in range(8)]


def test_expedition_routes_consequential_events_and_resources(tmp_path: Path):
    from app.core.map_generator import generate_layered_map_skeleton
    from app.core.models import MapGenConfig, NodeType

    # 1. 长路线（14 层，30~50 节点）且每层具备路线差异与精英高风险高回报节点
    cfg = MapGenConfig(num_layers=14, min_nodes_per_layer=3, max_nodes_per_layer=4)
    nodes, _, start_id = generate_layered_map_skeleton(map_config=cfg)
    assert start_id == "node_start"
    assert 30 <= len(nodes) <= 55
    assert any(n.risk_level == "elite" and n.reward_hint == "rare_loot" and n.supply_cost == 2 for n in nodes)

    by_layer: dict[int, list] = {}
    for n in nodes:
        by_layer.setdefault(n.layer, []).append(n)
    for mid in range(1, 13):
        assert len({n.node_type for n in by_layer[mid]}) >= 2

    # 2. 城镇有限整备 + 补给/压力系统 + 事件有后果选择（失败即结束，不可无限重掷）
    store, svc = _make_service(tmp_path)
    snap = svc.init_world(world_id="dark_forest", use_random_map=True, map_config=MapGenConfig(num_layers=6))
    assert snap["current_node"]["active_event"]["event_type"] == "rest"
    assert snap["player"]["supplies"] == 8
    assert snap["player"]["stress"] == 0

    # 城镇执行 1 次补给 + 结束整备
    r1 = svc.town_action("resupply")
    assert r1["supplies_delta"] == 4
    assert r1["remaining_services"] == 1
    r2 = svc.town_action("leave_town")
    assert r2["action_type"] == "leave_town"

    # 找一个第 1 层的事件节点或移动到一个节点验证补给消耗
    first_nb = svc.get_snapshot()["neighbors"][0]
    sup_before = store.get_entity("player_1").supplies  # type: ignore[union-attr]
    svc.move_to(first_nb["node_id"])
    p_after = store.get_entity("player_1")
    assert p_after is not None
    assert p_after.supplies == sup_before - first_nb["supply_cost"]

    # 高压力 >= 60 对有效意志/运气施加透明惩罚
    p_after.stress = 65
    eff = p_after.get_effective_attributes()
    assert eff.will == p_after.attributes.will - 5
    assert eff.fortune == p_after.attributes.fortune - 5

    # 验证遭遇事件结构化方案：失败后立即结算，不能原样重掷
    cur_node = store.get_node(svc.get_snapshot()["current_node"]["node_id"])
    assert cur_node is not None
    cur_node.node_type = NodeType.EVENT
    cur_node.active_event = None
    cur_node.event_resolved = False
    evt, _ = svc._prepare_node_event(cur_node, all_entities={"player_1": p_after})
    assert evt is not None and evt.event_type == EventType.ENCOUNTER
    assert len(evt.choices) == 3
    store.save_node(cur_node)
    store.save_entity(p_after)

    check_choice = next(c for c in evt.choices if c.choice_type == "check")
    with patch(
        "app.services.game_services.roll_check",
        return_value={
            "attr_value": 40,
            "difficulty": 5,
            "base_roll": 88,
            "extra_dice": [],
            "extra_rolls": [],
            "combos": [],
            "combo_bonus": 0,
            "final_value": 93,
            "outcome": CheckOutcome.FAILURE,
        },
    ):
        res = svc.resolve_event_choice(check_choice.choice_id)

    assert res["is_success"] is False
    assert res["event_resolved"] is True
    assert res["stress_delta"] > 0
    with pytest.raises(ValueError, match="已结束"):
        svc.resolve_event_choice(check_choice.choice_id)
    store.engine.dispose()


def test_boss_stronger_than_late_elite_and_no_double_strength_scaling(tmp_path: Path):
    """验证终局 Boss 属性/血量高于同层级精英与普通敌人，且 enemy_strength 不会被二次叠乘"""
    store, svc = _make_service(tmp_path)
    normal_node = MapNode(
        node_id="n_norm",
        node_name="普通区",
        node_type=NodeType.COMBAT,
        description="test",
        difficulty=18,
        risk_level="normal",
    )
    elite_node = MapNode(
        node_id="n_elite",
        node_name="精英区",
        node_type=NodeType.COMBAT,
        description="test",
        difficulty=18,
        risk_level="elite",
        special_tag="elite",
    )
    boss_node = MapNode(
        node_id="n_boss",
        node_name="终局区",
        node_type=NodeType.COMBAT,
        description="test",
        difficulty=18,
        risk_level="boss",
        is_boss_node=True,
    )
    norm_e = svc._build_random_enemy(normal_node, genre="暗黑奇幻", enemy_strength=1.0)
    elite_e = svc._build_random_enemy(elite_node, genre="暗黑奇幻", enemy_strength=1.0)
    boss_e = svc._build_random_enemy(boss_node, genre="暗黑奇幻", enemy_strength=1.0)

    assert norm_e.max_hp < elite_e.max_hp < boss_e.max_hp
    assert norm_e.attributes.strength < elite_e.attributes.strength < boss_e.attributes.strength
    store.engine.dispose()


def test_town_rest_respects_service_limit_and_rest_check_no_loot_farming(tmp_path: Path):
    """验证聊天 rest 受城镇次数限制且城镇自由检定不会零风险刷战利品或提前关闭城镇"""
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest", use_random_map=True)

    # 城镇自由检定大成功：不得掉落战利品、不得提前结束城镇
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
        chk = svc.attribute_check("intelligence", intent_summary="搜查营地")
    assert chk["dropped_loot"] == []
    assert chk["learned_skill"] is None
    assert chk["event_resolved"] is False

    # town_rest 消耗 1 次整备配额，与 town_action 共享上限（2 次）
    r1 = svc.town_action("resupply")
    assert r1["remaining_services"] == 1
    r2 = svc.town_rest()
    assert r2["remaining_services"] == 0
    assert r2["event_resolved"] is True
    with pytest.raises(ValueError, match="已经结束"):
        svc.town_rest()
    store.engine.dispose()


def test_use_item_in_combat_is_quick_action_once_per_turn_and_blocks_key(tmp_path: Path):
    """验证战斗中消耗品为每回合限 1 次的快速动作，主行动（如防守架势）后重置，且战斗中禁止用钥匙开锁"""
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest", use_random_map=False)

    player = store.get_entity("player_1")
    assert player is not None
    player.hp = 40
    pot1 = Item(item_id="pot_1", name="治疗药水1", description="恢复生命", item_type="consumable", heal_hp=15, width=1, height=1)
    pot2 = Item(item_id="pot_2", name="治疗药水2", description="恢复生命", item_type="consumable", heal_hp=15, width=1, height=1)
    key = Item(item_id="key_1", name="铁钥匙", description="开锁", item_type="key", key_tag="iron_key", width=1, height=1)
    player.inventory.items = [
        PlacedItem(item=pot1, x=0, y=0),
        PlacedItem(item=pot2, x=1, y=0),
        PlacedItem(item=key, x=2, y=0),
    ]
    store.save_entity(player)

    nodes = store.list_nodes()
    combat_node = next(n for n in nodes if n.node_type == NodeType.COMBAT)
    combat_node.active_event = NodeEvent(
        event_id="evt_cbt",
        event_type=EventType.COMBAT,
        title="战斗",
        description="敌袭",
        resolved=False,
    )
    combat_node.event_resolved = False
    store.save_node(combat_node)
    w = store.get_world()
    assert w is not None
    store.save_world(version=w["version"], action_count=w["action_count"], current_node_id=combat_node.node_id, meta=w["meta"])

    with pytest.raises(ValueError, match="战斗进行中无法使用钥匙"):
        svc.use_item("key_1")

    res = svc.use_item("pot_1")
    assert res["healed_hp"] == 15
    assert res["quick_action"] is True
    assert res["enemy_turns"] == []

    # 同回合禁止连续使用第 2 瓶快速道具
    with pytest.raises(ValueError, match="本回合已使用过"):
        svc.use_item("pot_2")

    # 执行主行动「防守架势」后，快速道具额度重置
    def_res = svc.defend()
    assert def_res["action"] == "defend"
    assert len(def_res["enemy_turns"]) >= 1
    res2 = svc.use_item("pot_2")
    assert res2["quick_action"] is True
    store.engine.dispose()


def test_enemy_applied_status_keeps_full_duration_after_turn(tmp_path: Path):
    """验证敌人回合新施加的 2 回合状态不会被当回合立刻 tick 成 1 回合"""
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest", use_random_map=False)

    nodes = store.list_nodes()
    combat_node = next(n for n in nodes if n.node_type == NodeType.COMBAT)
    enemy_id = combat_node.enemy_ids[0]
    combat_node.active_event = NodeEvent(
        event_id="evt_st",
        event_type=EventType.COMBAT,
        title="战斗",
        description="敌袭",
        resolved=False,
    )
    combat_node.event_resolved = False
    store.save_node(combat_node)
    w = store.get_world()
    assert w is not None
    store.save_world(version=w["version"], action_count=w["action_count"], current_node_id=combat_node.node_id, meta=w["meta"])

    with (
        patch.object(svc, "_choose_enemy_intent", return_value="intimidate"),
        patch(
            "app.services.game_services.roll_check",
            return_value={
                "attr_value": 50,
                "difficulty": 0,
                "base_roll": 20,
                "extra_dice": [],
                "extra_rolls": [],
                "combos": [],
                "combo_bonus": 0,
                "final_value": 20,
                "outcome": CheckOutcome.SUCCESS,
            },
        ),
    ):
        svc.attack("player_1", enemy_id, attr_name="strength")

    p_after = store.get_entity("player_1")
    assert p_after is not None
    daze = next((ef for ef in p_after.status_effects if ef.name == "震慑"), None)
    assert daze is not None and daze.duration == 2
    store.engine.dispose()


def test_unlock_matches_second_locked_neighbor_and_loader_skips_bad_json(tmp_path: Path):
    """验证背包钥匙可解锁第二个上锁相邻节点，且损坏 JSON 不阻断加载其他剧本"""
    from app.core.world_loader import load_world_template

    # 1. 损坏 JSON 不阻断加载合法剧本
    worlds_dir = tmp_path / "worlds"
    worlds_dir.mkdir()
    (worlds_dir / "aaa_broken.json").write_text("{not valid json", encoding="utf-8")
    valid_src = Path(__file__).resolve().parents[1] / "data" / "worlds" / "dark_forest.json"
    (worlds_dir / "dark_forest.json").write_text(valid_src.read_text(encoding="utf-8"), encoding="utf-8")
    tpl = load_world_template("dark_forest", worlds_dir=worlds_dir)
    assert tpl.world_id == "dark_forest"

    # 2. 解锁第二个上锁相邻节点
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest", use_random_map=False)
    cur = store.get_node(store.get_world()["current_node_id"])  # type: ignore[index]
    assert cur is not None
    n_a = MapNode(
        node_id="lock_a",
        node_name="密室A",
        node_type=NodeType.EVENT,
        description="A",
        difficulty=5,
        neighbor_nodes=[cur.node_id],
        is_locked=True,
        required_key="key_a",
    )
    n_b = MapNode(
        node_id="lock_b",
        node_name="密室B",
        node_type=NodeType.EVENT,
        description="B",
        difficulty=5,
        neighbor_nodes=[cur.node_id],
        is_locked=True,
        required_key="key_b",
    )
    cur.neighbor_nodes = ["lock_a", "lock_b"]
    store.save_node(n_a)
    store.save_node(n_b)
    store.save_node(cur)

    player = store.get_entity("player_1")
    assert player is not None
    player.inventory.items = [
        PlacedItem(
            item=Item(
                item_id="item_key_b",
                name="钥匙B",
                description="开密室B",
                item_type="key",
                key_tag="key_b",
            ),
            x=0,
            y=0,
        )
    ]
    store.save_entity(player)

    res = svc.use_item("item_key_b")
    assert res["target_node_id"] == "lock_b"
    assert store.get_node("lock_b").is_locked is False  # type: ignore[union-attr]
    assert store.get_node("lock_a").is_locked is True  # type: ignore[union-attr]
    store.engine.dispose()


def test_roguelike_one_way_dag_shop_treasure_campfire_upgrade_and_skill_reward(tmp_path: Path):
    """验证单向分层 DAG、营火磨砺战技、行商交易、遗物宝箱 3 选 1 与技能 3 选 1 闭环"""
    store, svc = _make_service(tmp_path)
    snap = svc.init_world(world_id="dark_forest", use_random_map=True)

    # 1. 验证单向分层 DAG（所有连边均严格指向下一层，不可回头）
    node_map = {n["node_id"]: n for n in snap["all_nodes"]}
    for n in snap["all_nodes"]:
        for nb_id in n["neighbor_nodes"]:
            assert node_map[nb_id]["layer"] == n["layer"] + 1

    # 2. 验证地图包含行商与遗物宝箱节点
    types_present = {n["node_type"] for n in snap["all_nodes"]}
    assert "shop" in types_present
    assert "treasure" in types_present

    # 3. 营火磨砺战技（强化技能名带 +、降低 MP 消耗）
    first_skill = snap["player"]["skills"][0]
    upg = svc.town_action("upgrade_skill", skill_id=first_skill["skill_id"])
    assert "磨砺战技" in upg["summary"]
    p_after_upg = store.get_entity("player_1")
    assert p_after_upg is not None
    assert p_after_upg.skills[0].name.endswith("+")
    assert p_after_upg.skills[0].mp_cost <= first_skill["mp_cost"]

    # 4. 行商补给站购买与离开
    shop_node = next(n for n in store.list_nodes() if n.node_type == NodeType.SHOP)
    svc._prepare_node_event(shop_node, all_entities={"player_1": p_after_upg})
    store.save_node(shop_node)
    w = store.get_world()
    assert w is not None
    store.save_world(version=w["version"], action_count=w["action_count"], current_node_id=shop_node.node_id, meta=w["meta"])
    p_after_upg.gold = 200
    store.save_entity(p_after_upg)

    supply_offer = next(o for o in shop_node.active_event.shop_offers if o.kind == "supply")  # type: ignore[union-attr]
    buy_res = svc.buy_shop_offer(supply_offer.offer_id)
    assert buy_res["gold"] == 200 - supply_offer.price
    svc.leave_shop()
    assert store.get_node(shop_node.node_id).event_resolved is True  # type: ignore[union-attr]

    # 5. 遗物宝箱 3 选 1 拾取
    tr_node = next(n for n in store.list_nodes() if n.node_type == NodeType.TREASURE)
    svc._prepare_node_event(tr_node, all_entities={"player_1": store.get_entity("player_1")})  # type: ignore[dict-item]
    store.save_node(tr_node)
    w2 = store.get_world()
    assert w2 is not None
    store.save_world(version=w2["version"], action_count=w2["action_count"], current_node_id=tr_node.node_id, meta=w2["meta"])
    assert tr_node.active_event is not None and len(tr_node.active_event.treasure_choices) == 3
    chosen_item_id = tr_node.active_event.treasure_choices[0].item_id
    svc.pick_treasure(chosen_item_id)
    p_tr = store.get_entity("player_1")
    assert p_tr is not None
    assert any(i.item_id == chosen_item_id for i in p_tr.inventory.pending_loot)
    assert store.get_node(tr_node.node_id).event_resolved is True  # type: ignore[union-attr]

    # 6. 压力 100 临界检定（大成功顿悟）
    p_tr.stress = 100
    with patch(
        "app.services.game_services.roll_check",
        return_value={
            "attr_value": 50,
            "difficulty": 5,
            "base_roll": 2,
            "extra_dice": [],
            "extra_rolls": [],
            "combos": [],
            "combo_bonus": 0,
            "final_value": 2,
            "outcome": CheckOutcome.CRITICAL_SUCCESS,
        },
    ):
        st_evt = svc._check_stress_threshold(p_tr)
    assert st_evt is not None and st_evt["kind"] == "virtue"
    assert p_tr.stress == 0
    assert any(ef.name == "顿悟" for ef in p_tr.status_effects)
    store.engine.dispose()


def test_skill_cooldown_and_synergy_combo_detonate_and_echo(tmp_path: Path):
    """验证技能冷却阻止无脑单技能复读，且 起手挂印→引爆终结 / 连携追击 正确触发倍率、返蓝与减冷却"""
    from app.core.models import Skill

    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest", use_random_map=False)

    nodes = store.list_nodes()
    combat_node = next(n for n in nodes if n.node_type == NodeType.COMBAT)
    enemy_id = combat_node.enemy_ids[0]
    enemy = store.get_entity(enemy_id)
    assert enemy is not None
    enemy.hp = 200
    enemy.max_hp = 200
    store.save_entity(enemy)

    combat_node.active_event = NodeEvent(
        event_id="evt_syn",
        event_type=EventType.COMBAT,
        title="战斗",
        description="连携测试",
        resolved=False,
    )
    combat_node.event_resolved = False
    store.save_node(combat_node)
    w = store.get_world()
    assert w is not None
    store.save_world(version=w["version"], action_count=w["action_count"], current_node_id=combat_node.node_id, meta=w["meta"])

    sk_setup = Skill(
        skill_id="sk_setup",
        name="破甲起手",
        attr_name="strength",
        mp_cost=8,
        target_type="enemy",
        effect_type="debuff_attack",
        damage_bonus=2,
        status_name="破甲",
        status_modifier={"tolerance": -12},
        status_duration=3,
        synergy_role="setup",
        cooldown=1,
    )
    sk_detonate = Skill(
        skill_id="sk_det",
        name="脉冲引爆",
        attr_name="intelligence",
        mp_cost=12,
        target_type="enemy",
        effect_type="damage",
        damage_bonus=6,
        pierce_tolerance=True,
        synergy_role="detonate",
        cooldown=2,
    )
    sk_echo = Skill(
        skill_id="sk_echo",
        name="疾影连携",
        attr_name="dexterity",
        mp_cost=10,
        target_type="enemy",
        effect_type="damage",
        damage_bonus=4,
        synergy_role="echo",
        cooldown=1,
    )
    player = store.get_entity("player_1")
    assert player is not None
    player.skills = [sk_setup, sk_detonate, sk_echo]
    player.mp = 50
    player.max_mp = 50
    store.save_entity(player)

    with patch(
        "app.services.game_services.roll_check",
        return_value={
            "attr_value": 50,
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
        # 1. 起手挂印
        r1 = svc.cast_skill("sk_setup", target_id=enemy_id)
        assert r1["applied_effect"]["name"] == "破甲"
        # 同技能进入冷却，无法下回合立刻复读
        with pytest.raises(ValueError, match="冷却中"):
            svc.cast_skill("sk_setup", target_id=enemy_id)

        # 2. 切换引爆技能 -> 触发连携引爆 ×1.5 并返还 4 MP
        r2 = svc.cast_skill("sk_det", target_id=enemy_id)
        assert r2["synergy_triggered"] is not None
        assert r2["synergy_triggered"]["role"] == "detonate"
        assert r2["synergy_triggered"]["mp_refund"] == 4

        # 3. 切换连携追击技能 -> 耗蓝减半（10->5）、触发 echo 并减少 sk_det 冷却
        r3 = svc.cast_skill("sk_echo", target_id=enemy_id)
        assert r3["mp_cost"] == 5
        assert r3["synergy_triggered"] is not None
        assert r3["synergy_triggered"]["role"] == "echo"

    p_end = store.get_entity("player_1")
    assert p_end is not None
    det_after = next(s for s in p_end.skills if s.skill_id == "sk_det")
    # sk_det 原本 cd=2，被 echo 减 1 + 回合结束 tick 1 -> 直接清零就绪！
    assert det_after.current_cooldown == 0
    store.engine.dispose()


def test_item_icon_type_mapping_and_legacy_compat():
    """验证方案 2：item_generator 通过简短 icon_type 枚举直接映射本地 8×8 像素图标库，无需 LLM 输出 64 字符矩阵"""
    from app.core.item_generator import _sanitize_item
    from app.core.pixel_icons import ICON_TYPES, sanitize_icon

    assert {"blade", "shield", "staff", "gem", "scroll", "armor", "ring", "boot"}.issubset(set(ICON_TYPES))
    shield_icon = sanitize_icon(None, name="未知物件", icon_type="shield")
    assert len(shield_icon) == 8 and all(len(row) == 8 for row in shield_icon)
    assert shield_icon == sanitize_icon("shield", name="未知物件")

    item = _sanitize_item(
        {
            "name": "裂纹圆盾",
            "description": "边缘卷刃的硬木铁箍圆盾。",
            "rarity": "rare",
            "shape": [[1, 1], [1, 1]],
            "modifiers": {"tolerance": 6},
            "icon_type": "shield",
        },
        forced_rarity="rare",
    )
    assert item.icon == shield_icon


def test_combat_reward_prefetch_and_concurrent_settlement(tmp_path: Path):
    """验证方案 1 + 3：进入战斗后台预生成命中后零等待且不重复调 LLM；未命中时战利品与技能并发生成"""
    import time
    from app.core.models import Item, Skill

    store, svc = _make_service(tmp_path)
    svc.llm_provider = lambda: object()
    svc.init_world(world_id="dark_forest", use_random_map=False)

    nodes = store.list_nodes()
    combat_node = next(n for n in nodes if n.node_type == NodeType.COMBAT and not n.is_boss_node)
    enemy_id = combat_node.enemy_ids[0]
    enemy = store.get_entity(enemy_id)
    assert enemy is not None
    enemy.hp = 1
    enemy.max_hp = 20
    store.save_entity(enemy)

    combat_node.active_event = NodeEvent(
        event_id="evt_prefetch",
        event_type=EventType.COMBAT,
        title="伏击",
        description="测试预生成",
    )
    combat_node.event_resolved = False
    store.save_node(combat_node)
    world = store.get_world()
    assert world is not None
    store.commit_turn(
        version=world["version"] + 1,
        action_count=world["action_count"],
        current_node_id=combat_node.node_id,
        expected_version=world["version"],
    )

    loot_calls = 0
    skill_calls = 0

    def fake_loot(world_meta, fortune_value, count, context):
        nonlocal loot_calls
        loot_calls += 1
        time.sleep(0.15)
        items = [
            Item(
                item_id=f"pf_item_{loot_calls}_{idx}",
                name=f"测试战利品{idx}",
                description="预生成测试",
                rarity="common",
                width=1,
                height=1,
                shape=[[1]],
                modifiers={"strength": 2},
            )
            for idx in range(count)
        ]
        return items, None

    def fake_skill(*, owned_roles, existing_names, world_meta, node_name, killed_names):
        nonlocal skill_calls
        skill_calls += 1
        time.sleep(0.15)
        return [
            Skill(
                skill_id=f"pf_sk_{skill_calls}",
                name=f"预生成斩击{skill_calls}",
                description="测试技能",
                attr_name="strength",
                mp_cost=8,
                target_type="enemy",
                effect_type="damage",
                damage_bonus=4,
            )
        ]

    svc._generate_loot_items_only = fake_loot  # type: ignore[method-assign]
    svc._build_combat_skill_choices = fake_skill  # type: ignore[method-assign]

    player = store.get_entity("player_1")
    assert player is not None
    player.skills = []  # 未满 2 技能确保 100% 触发技能三选一
    store.save_entity(player)

    # 1. 触发后台预生成并等待后台线程完成
    world_now = store.get_world()
    assert world_now is not None
    svc.prefetch_combat_rewards(
        world_meta=world_now["meta"],
        node=combat_node,
        player=player,
        enemies=[enemy],
    )
    time.sleep(0.25)
    assert loot_calls == 1
    assert skill_calls == 1

    # 2. 击杀结算应直接命中缓存（不重复调用 LLM，耗时远小于 0.15s）
    t0 = time.monotonic()
    with patch(
        "app.services.game_services.roll_check",
        return_value={
            "attr_value": 60,
            "difficulty": 0,
            "base_roll": 5,
            "extra_dice": [],
            "extra_rolls": [],
            "combos": [],
            "combo_bonus": 0,
            "final_value": 5,
            "outcome": CheckOutcome.SUCCESS,
        },
    ):
        res = svc.attack("player_1", enemy_id, attr_name="strength")
    elapsed_cached = time.monotonic() - t0

    assert res["combat_ended"] is True
    assert len(res["dropped_loot"]) == 2
    assert loot_calls == 1
    assert skill_calls == 1
    assert elapsed_cached < 0.12
    p_after = store.get_entity("player_1")
    assert p_after is not None
    assert len(p_after.skill_reward_choices) == 1

    # 3. 缓存未命中时，战利品与技能应并发执行（两个各 0.15s，总耗时应 < 0.28s）
    enemy.hp = 1
    enemy.is_alive = True
    store.save_entity(enemy)
    combat_node.event_resolved = False
    combat_node.active_event.resolved = False
    store.save_node(combat_node)
    svc._clear_combat_reward_cache()

    t1 = time.monotonic()
    with patch(
        "app.services.game_services.roll_check",
        return_value={
            "attr_value": 60,
            "difficulty": 0,
            "base_roll": 5,
            "extra_dice": [],
            "extra_rolls": [],
            "combos": [],
            "combo_bonus": 0,
            "final_value": 5,
            "outcome": CheckOutcome.SUCCESS,
        },
    ):
        res2 = svc.attack("player_1", enemy_id, attr_name="strength")
    elapsed_concurrent = time.monotonic() - t1

    assert res2["combat_ended"] is True
    assert loot_calls == 2
    assert skill_calls == 2
    assert elapsed_concurrent < 0.28
    store.engine.dispose()
