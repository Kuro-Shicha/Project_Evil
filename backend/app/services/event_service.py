import random
from typing import Any
import uuid

from app.core.dice import CheckOutcome
from app.core.models import (
    Attributes,
    Entity,
    EventType,
    MapNode,
    NodeEvent,
    NodeType,
    StatusEffect,
)
from app.core.node_renderer import (
    fallback_node_description,
    fallback_node_name,
    render_node_content_via_llm,
)


VALID_ATTRS = ("strength", "dexterity", "intelligence", "fortune", "will", "tolerance")

# 节点类型仅决定到达该节点时，不同随机事件类型的生成概率
NODE_EVENT_WEIGHTS: dict[NodeType, dict[EventType, float]] = {
    NodeType.TOWN: {
        EventType.REST: 0.70,
        EventType.ENCOUNTER: 0.25,
        EventType.COMBAT: 0.05,
    },
    NodeType.EVENT: {
        EventType.ENCOUNTER: 0.65,
        EventType.COMBAT: 0.25,
        EventType.REST: 0.10,
    },
    NodeType.COMBAT: {
        EventType.COMBAT: 0.75,
        EventType.ENCOUNTER: 0.20,
        EventType.REST: 0.05,
    },
}

RANDOM_EVENT_TEMPLATES: dict[EventType, list[tuple[str, str]]] = {
    EventType.REST: [
        ("安全休整", "周围暂时没有迫近的威胁，有一处可供喘息的落脚点，你可以休整恢复状态，或顺手搜寻附近。"),
        ("路边补给", "角落里留着前人遗落的补给与余温尚存的火堆，适合整备恢复后再出发。"),
        ("短暂安宁", "这里风平浪静，你可以趁机包扎伤口、恢复状态，准备接下来的行程。"),
    ],
    EventType.ENCOUNTER: [
        ("异常机关", "前方的通道藏着一道不起眼的机关装置，必须想办法破解或绕开才能继续前进。"),
        ("上锁旧箱", "一只上锁的旧箱子半埋在角落里，缝隙中透出异样微光，需要谨慎处置。"),
        ("可疑行者", "一名行踪可疑的陌生人挡在路中央打量着你，必须通过交涉、威慑或试探来化解局面。"),
        ("突发异变", "周围突然出现难以忽视的异常状况封锁了去路，你必须采取行动应对眼前困境。"),
    ],
    EventType.COMBAT: [
        ("突袭遭遇战", "阴影中窜出充满敌意的目标封住了退路，必须将其击败才能安全离开！"),
        ("迎面截击", "敌对目标已经锁定了你的位置并摆出进攻架势，战斗一触即发！"),
        ("危险伏击", "一阵急促的动静后，潜伏在此处的敌人亮出武器扑了过来！"),
    ],
}

# 不同风险等级在自由检定失败时的确定性代价
RISK_HP_PENALTY = {
    "low": {"failure": 0, "critical_failure": 5},
    "medium": {"failure": 8, "critical_failure": 15},
    "high": {"failure": 15, "critical_failure": 25},
}


class EventMixin:
    """节点随机事件准备、自由属性检定、休整、奖励骰与 NPC 对话模块"""

    def _build_random_enemy(
        self, node: MapNode, genre: str, enemy_strength: float = 1.0
    ) -> Entity:
        """动态构造匹配节点难度与敌人强度倍率的普通敌人或终局首领（名称可再由 LLM 渲染）"""
        is_cyber = "赛博" in genre
        if node.is_boss_node:
            names = (
                ["失控重装机甲", "黑冰核心守卫", "义体领主"]
                if is_cyber
                else ["腐化深渊领主", "血斧督军", "古墓骸骨王"]
            )
            name = random.choice(names)
            base_stat = 56
            base_hp = 115
            mp_val = 40
            dice = [6, 6]
        else:
            names = (
                ["失控巡逻机", "义体劫匪", "黑市雇佣兵"]
                if is_cyber
                else ["游荡劫匪", "潜伏暗影兽", "腐化哨兵"]
            )
            name = random.choice(names)
            diff = max(0, node.difficulty)
            base_stat = max(30, min(68, 36 + diff * 2))
            base_hp = max(45, 55 + diff * 3)
            mp_val = 20
            dice = [4] if diff < 10 else [4, 6]

        strength_mult = max(0.5, min(2.0, float(enemy_strength)))
        stat_val = max(18, min(92, int(round(base_stat * strength_mult))))
        max_hp = max(25, int(round(base_hp * strength_mult)))
        return Entity(
            entity_id=f"enemy_{'boss' if node.is_boss_node else 'rand'}_{uuid.uuid4().hex[:6]}",
            name=name,
            is_player=False,
            attributes=Attributes(
                strength=stat_val,
                dexterity=max(18, min(92, stat_val - 2)),
                intelligence=max(18, min(92, stat_val - 6)),
                fortune=max(18, min(85, int(round(30 * strength_mult)))),
                will=max(18, min(92, stat_val - 4)),
                tolerance=stat_val,
            ),
            hp=max_hp,
            max_hp=max_hp,
            mp=mp_val,
            max_mp=mp_val,
            is_alive=True,
            extra_dice=dice,
            status_effects=[],
        )

    def _prepare_node_event(
        self,
        node: MapNode,
        all_entities: dict[str, Entity],
        genre: str = "暗黑奇幻",
        world_meta: dict[str, Any] | None = None,
        prev_node_name: str | None = None,
    ) -> tuple[NodeEvent | None, list[Entity]]:
        """纯内存准备节点随机事件与按需 LLM 懒渲染（不直接写库，供调用方统一单事务原子提交）"""
        if node.active_event is not None or node.event_resolved:
            return None, []

        alive_preset = [
            eid for eid in node.enemy_ids if eid in all_entities and all_entities[eid].is_alive
        ]
        if node.is_boss_node or (node.node_type == NodeType.COMBAT and alive_preset):
            chosen_type = EventType.COMBAT
        else:
            weights_map = NODE_EVENT_WEIGHTS.get(node.node_type, NODE_EVENT_WEIGHTS[NodeType.EVENT])
            event_types = list(weights_map.keys())
            weights = list(weights_map.values())
            chosen_type = random.choices(event_types, weights=weights, k=1)[0]

        title, desc = random.choice(RANDOM_EVENT_TEMPLATES[chosen_type])
        spawned_entities: list[Entity] = []
        spawned_enemy: Entity | None = None
        existing_enemy_names: list[str] = []

        enemy_strength = float(
            ((world_meta or {}).get("map_config") or {}).get("enemy_strength", 1.0)
        )
        if chosen_type == EventType.COMBAT:
            if alive_preset:
                node.enemy_ids = alive_preset
                existing_enemy_names = [all_entities[eid].name for eid in alive_preset]
            else:
                spawned_enemy = self._build_random_enemy(
                    node, genre=genre, enemy_strength=enemy_strength
                )
                spawned_entities.append(spawned_enemy)
                node.enemy_ids = [spawned_enemy.entity_id]
                existing_enemy_names = [spawned_enemy.name]
        else:
            node.enemy_ids = []

        if not node.content_generated:
            rendered: dict[str, str] = {}
            if self.llm_provider is not None:
                try:
                    llm = self.llm_provider()
                    rendered = render_node_content_via_llm(
                        llm,
                        world_meta=world_meta or {"genre": genre},
                        node=node,
                        event_type=chosen_type,
                        prev_node_name=prev_node_name,
                        existing_enemy_names=existing_enemy_names,
                        need_enemy_name=spawned_enemy is not None,
                    )
                except Exception:
                    rendered = {}

            node.node_name = rendered.get("node_name") or fallback_node_name(node, genre)
            node.description = rendered.get("node_description") or fallback_node_description(node, genre)
            if rendered.get("event_title"):
                title = rendered["event_title"]
            if rendered.get("event_description"):
                desc = rendered["event_description"]
            if spawned_enemy is not None and rendered.get("enemy_name"):
                spawned_enemy.name = rendered["enemy_name"]
                existing_enemy_names = [spawned_enemy.name]
            node.content_generated = True

        if chosen_type == EventType.COMBAT and existing_enemy_names:
            enemy_names_str = "、".join(existing_enemy_names)
            if enemy_names_str not in desc:
                desc = f"{desc}（遭遇敌人：{enemy_names_str}）"

        evt = NodeEvent(
            event_id=f"evt_{uuid.uuid4().hex[:8]}",
            event_type=chosen_type,
            title=title,
            description=desc,
            resolved=False,
        )
        node.active_event = evt
        node.event_resolved = False
        return evt, spawned_entities

    def _get_move_lock_reason(
        self, current_node: MapNode, all_entities: dict[str, Entity]
    ) -> str | None:
        """检查当前节点的随机事件是否已结束，未结束前禁止离开该节点"""
        if current_node.event_resolved:
            return None
        evt = current_node.active_event
        if evt is None:
            return None
        if evt.event_type == EventType.COMBAT:
            alive_enemies = [
                all_entities[eid].name
                for eid in current_node.enemy_ids
                if eid in all_entities and all_entities[eid].is_alive
            ]
            if alive_enemies:
                return f"【{current_node.node_name}】的随机战斗事件尚未结束（存活敌人：{'、'.join(alive_enemies)}），击败前无法离开"
            return None
        return f"【{current_node.node_name}】的随机事件「{evt.title}」尚未结束，必须先处理完才能离开"

    def _maybe_roll_bonus_dice(
        self,
        player: Entity,
        new_action_count: int,
        difficulty: int,
        did_increment: bool = True,
    ) -> dict[str, Any] | None:
        """每探索 5 个新节点触发一次运气检定获取额外骰子（大成功 d8 / 成功 d6 / 失败保底 d4 / 大失败无）"""
        if not did_increment or not player.is_alive:
            return None
        if new_action_count <= 0 or new_action_count % 5 != 0:
            return None

        fortune = player.get_effective_attributes().fortune
        luck_result = self._roll_check(
            fortune,
            extra_dice=player.extra_dice,
            difficulty=difficulty,
        )
        outcome = luck_result["outcome"]
        gained_die: int | None = None
        if outcome == CheckOutcome.CRITICAL_SUCCESS:
            gained_die = 8
        elif outcome in (CheckOutcome.SUCCESS, CheckOutcome.HARD_SUCCESS):
            gained_die = 6
        elif outcome == CheckOutcome.FAILURE:
            gained_die = 4

        if gained_die is not None:
            if len(player.extra_dice) < 5:
                player.extra_dice.append(gained_die)
            else:
                min_idx = player.extra_dice.index(min(player.extra_dice))
                if gained_die > player.extra_dice[min_idx]:
                    player.extra_dice[min_idx] = gained_die

        return {
            "luck_outcome": outcome.value,
            "luck_roll": {
                **luck_result,
                "actor_name": f"{player.name}(额外骰)",
                "attr_name": "fortune",
                "outcome": outcome.value,
            },
            "gained_die": gained_die,
            "extra_dice": list(player.extra_dice),
        }

    def town_rest(self, player_id: str = "player_1") -> dict:
        """休整事件专属原子动作：回满血蓝、清除负面异常状态并结束当前节点的休整事件"""
        with self._lock:
            world = self.store.get_world()
            if world is None:
                raise RuntimeError("世界尚未初始化")

            current_node = self.store.get_node(world["current_node_id"])
            player = self.store.get_entity(player_id)
            if current_node is None or player is None:
                raise ValueError("节点或玩家不存在")
            self._ensure_game_active(world, player)

            evt = current_node.active_event
            if current_node.event_resolved or evt is None:
                raise ValueError(f"【{current_node.node_name}】的随机事件已经结束，无法重复休整，请前往其他区域")
            if evt.event_type != EventType.REST:
                raise ValueError(f"当前位于【{current_node.node_name}】，当前触发的是「{evt.title}」而非休整事件，无法休整")

            healed_hp = player.max_hp - player.hp
            healed_mp = player.max_mp - player.mp
            cleared_effects = [e.name for e in player.status_effects]

            player.hp = player.max_hp
            player.mp = player.max_mp
            player.status_effects = []

            evt.resolved = True
            current_node.active_event = evt
            current_node.event_resolved = True

            new_version = world["version"] + 1
            payload = {
                "player_id": player.entity_id,
                "healed_hp": healed_hp,
                "healed_mp": healed_mp,
                "cleared_effects": cleared_effects,
                "hp": player.hp,
                "mp": player.mp,
            }
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
                nodes=[current_node],
                events=[(new_version, "town_rest", payload)],
            )
            return {"version": new_version, **payload}

    def attribute_check(
        self,
        attr_name: str,
        risk_level: str = "medium",
        player_id: str = "player_1",
        intent_summary: str = "",
        success_effect: dict[str, Any] | None = None,
    ) -> dict:
        with self._lock:
            return self._attribute_check_impl(
                attr_name=attr_name,
                risk_level=risk_level,
                player_id=player_id,
                intent_summary=intent_summary,
                success_effect=success_effect,
            )

    def _attribute_check_impl(
        self,
        attr_name: str,
        risk_level: str = "medium",
        player_id: str = "player_1",
        intent_summary: str = "",
        success_effect: dict[str, Any] | None = None,
    ) -> dict:
        """自由属性检定原语：确定性风险裁定、状态衰减与单事务原子提交"""
        if attr_name not in VALID_ATTRS:
            raise ValueError(f"不支持的属性名: {attr_name}，可选: {', '.join(VALID_ATTRS)}")

        world = self.store.get_world()
        if world is None:
            raise RuntimeError("世界尚未初始化")
        current_node = self.store.get_node(world["current_node_id"])
        player = self.store.get_entity(player_id)
        if current_node is None or player is None:
            raise ValueError("节点或玩家不存在")
        self._ensure_game_active(world, player)

        evt = current_node.active_event
        if current_node.event_resolved or evt is None:
            raise ValueError(f"【{current_node.node_name}】的随机事件已经结束，不会重复触发，请前往其他区域")

        # 风险等级完全由规则引擎根据事件类型与节点难度裁定
        risk_level = self._determine_risk_level(evt.event_type, current_node.difficulty)

        is_combat = evt.event_type == EventType.COMBAT
        is_encounter = evt.event_type == EventType.ENCOUNTER

        node_enemies: list[Entity] = [
            e
            for eid in current_node.enemy_ids
            if (e := self.store.get_entity(eid)) is not None
        ]
        alive_enemies = [e for e in node_enemies if e.is_alive]

        effective_attrs = player.get_effective_attributes()
        attr_value = getattr(effective_attrs, attr_name)
        roll_res = self._roll_check(
            attr_value,
            extra_dice=player.extra_dice,
            difficulty=current_node.difficulty,
        )
        outcome = roll_res["outcome"]
        is_success = outcome in (
            CheckOutcome.CRITICAL_SUCCESS,
            CheckOutcome.SUCCESS,
            CheckOutcome.HARD_SUCCESS,
        )

        hp_delta = 0
        added_status = None
        applied_effect: dict[str, Any] | None = None
        newly_applied_player_statuses: set[str] = set()
        newly_applied_enemy_statuses: dict[str, set[str]] = {}

        if outcome == CheckOutcome.CRITICAL_SUCCESS:
            if not is_combat:
                hp_delta = min(5, player.max_hp - player.hp)
                player.hp += hp_delta
        elif outcome == CheckOutcome.FAILURE:
            loss = RISK_HP_PENALTY[risk_level]["failure"]
            if is_encounter and loss == 0:
                loss = 4
            hp_delta = -loss
            player.hp = max(0, player.hp - loss)
        elif outcome == CheckOutcome.CRITICAL_FAILURE:
            loss = RISK_HP_PENALTY[risk_level]["critical_failure"]
            hp_delta = -loss
            player.hp = max(0, player.hp - loss)
            if is_encounter or risk_level == "high":
                effect = StatusEffect(name="轻伤", modifier={attr_name: -10}, duration=3)
                self._apply_status_effect(player, effect)
                newly_applied_player_statuses.add(effect.name)
                added_status = effect.name

        if player.hp == 0:
            player.is_alive = False

        if is_success and player.is_alive:
            eff_spec = success_effect if isinstance(success_effect, dict) else None
            if eff_spec is None and is_combat and alive_enemies:
                eff_spec = {
                    "target": "enemy",
                    "name": "破绽暴露",
                    "attr": "tolerance",
                    "polarity": "debuff",
                }
            if eff_spec is not None:
                magnitude, duration = (
                    (15, 4)
                    if outcome == CheckOutcome.CRITICAL_SUCCESS
                    else (10, 3)
                    if outcome == CheckOutcome.SUCCESS
                    else (6, 2)
                )
                eff_attr = str(eff_spec.get("attr", "")).strip()
                if eff_attr not in VALID_ATTRS:
                    eff_attr = "tolerance" if eff_spec.get("target") == "enemy" else attr_name
                eff_name = str(eff_spec.get("name", "")).strip()[:10]
                want_enemy = eff_spec.get("target") == "enemy" and bool(alive_enemies)

                if want_enemy:
                    target_id = eff_spec.get("target_id")
                    target_ent = next(
                        (e for e in alive_enemies if e.entity_id == target_id),
                        alive_enemies[0],
                    )
                    final_name = eff_name or "破绽暴露"
                    status_obj = StatusEffect(
                        name=final_name,
                        modifier={eff_attr: -magnitude},
                        duration=duration,
                    )
                    self._apply_status_effect(target_ent, status_obj)
                    newly_applied_enemy_statuses.setdefault(target_ent.entity_id, set()).add(
                        final_name
                    )
                    applied_effect = {
                        "target_id": target_ent.entity_id,
                        "target_name": target_ent.name,
                        "name": final_name,
                        "modifier": status_obj.modifier,
                        "duration": duration,
                    }
                else:
                    final_name = eff_name or "专注"
                    status_obj = StatusEffect(
                        name=final_name,
                        modifier={eff_attr: magnitude},
                        duration=duration,
                    )
                    self._apply_status_effect(player, status_obj)
                    newly_applied_player_statuses.add(final_name)
                    applied_effect = {
                        "target_id": player.entity_id,
                        "target_name": player.name,
                        "name": final_name,
                        "modifier": status_obj.modifier,
                        "duration": duration,
                    }

        entities_to_save: list[Entity] = [player]
        enemy_turns: list[dict[str, Any]] = []
        victory_now = False
        if is_combat:
            if player.is_alive and alive_enemies:
                enemy_turns = self._run_enemy_phase(alive_enemies, player, current_node.difficulty)
            for en in node_enemies:
                self._tick_status_effects(
                    en, skip_names=newly_applied_enemy_statuses.get(en.entity_id)
                )
            entities_to_save.extend(node_enemies)
            if node_enemies and all(not e.is_alive for e in node_enemies):
                evt.resolved = True
                current_node.active_event = evt
                current_node.event_resolved = True
                if current_node.is_boss_node and player.is_alive:
                    victory_now = True

        self._tick_status_effects(player, skip_names=newly_applied_player_statuses)

        dropped_loot: list[dict] = []
        loot_error: str | None = None
        learned_skill: dict | None = None
        pending_skill: dict | None = None
        event_resolved_now = False
        if evt.event_type in (EventType.ENCOUNTER, EventType.REST) and is_success:
            evt.resolved = True
            current_node.active_event = evt
            current_node.event_resolved = True
            event_resolved_now = True

            loot_count = 2 if outcome == CheckOutcome.CRITICAL_SUCCESS else 1
            context_desc = (
                f"玩家在【{current_node.node_name}】({evt.title}: {evt.description})中"
                f"执行了「{intent_summary or attr_name + '检定'}」，结果：{outcome.value}"
            )
            new_items, loot_error = self._safe_generate_loot(
                world=world,
                fortune_value=effective_attrs.fortune,
                count=loot_count,
                context=context_desc,
            )
            if new_items:
                player.inventory.pending_loot.extend(new_items)
                dropped_loot = [i.model_dump(mode="json") for i in new_items]

            # 遭遇/探索事件成功时按概率领悟新技能（大成功必得，普通成功 45% 概率）
            skill_chance = 1.0 if outcome == CheckOutcome.CRITICAL_SUCCESS else 0.45
            if player.is_alive and random.random() <= skill_chance:
                existing = [s.name for s in player.skills] + [s.name for s in player.pending_skills]
                new_skill = self._safe_generate_skill(
                    context=context_desc,
                    world_meta=world.get("meta") or {},
                    preferred_attr=attr_name,
                    existing_names=existing,
                )
                learned_skill, pending_skill = self._grant_skill_to_player(player, new_skill)

        new_version = world["version"] + 1
        updated_meta = dict(world.get("meta") or {})
        if not player.is_alive:
            updated_meta["game_status"] = "defeat"
        elif victory_now:
            updated_meta["game_status"] = "victory"

        payload = {
            "player_id": player.entity_id,
            "node_id": current_node.node_id,
            "node_type": current_node.node_type.value,
            "attr_name": attr_name,
            "risk_level": risk_level,
            "intent_summary": intent_summary,
            "roll_result": {
                **roll_res,
                "actor_name": player.name,
                "attr_name": attr_name,
                "outcome": outcome.value,
            },
            "hp_delta": hp_delta,
            "added_status": added_status,
            "applied_effect": applied_effect,
            "event_resolved": current_node.event_resolved,
            "event_resolved_now": event_resolved_now,
            "enemy_turns": enemy_turns,
            "dropped_loot": dropped_loot,
            "loot_error": loot_error,
            "learned_skill": learned_skill,
            "pending_skill": pending_skill,
            "player_hp": player.hp,
            "player_is_alive": player.is_alive,
            "victory": victory_now,
        }
        events_to_append: list[tuple[int, str, dict[str, Any]]] = [
            (new_version, "attribute_check", payload)
        ]
        if victory_now:
            new_version += 1
            events_to_append.append(
                (
                    new_version,
                    "game_victory",
                    {
                        "player_id": player.entity_id,
                        "boss_node_id": current_node.node_id,
                        "goal": updated_meta.get("goal", ""),
                    },
                )
            )
        self.store.commit_turn(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
            expected_version=world["version"],
            entities=entities_to_save,
            nodes=[current_node],
            events=events_to_append,
            meta=updated_meta,
        )
        return {"version": new_version, **payload}

    def talk_npc(self, npc_ref: str, topic: str = "", player_id: str = "player_1") -> dict:
        """确定性 NPC 对话原语：守住铁律——死人（已阵亡 NPC 或敌人）绝不可对话或复活"""
        with self._lock:
            world = self.store.get_world()
            player = self.store.get_entity(player_id)
            if world is None or player is None:
                raise ValueError("世界或玩家不存在")
            self._ensure_game_active(world, player)

            current_node = self.store.get_node(world["current_node_id"])
            if current_node is None:
                raise ValueError("当前节点不存在")

            for eid in current_node.enemy_ids:
                enemy = self.store.get_entity(eid)
                if enemy is not None and (enemy.entity_id == npc_ref or enemy.name == npc_ref):
                    if not enemy.is_alive:
                        raise ValueError(f"【{enemy.name}】已经死亡，无法与其对话")
                    raise ValueError(f"【{enemy.name}】处于敌对状态，无法和平对话，请通过战斗或属性检定应对")

            target_npc = next(
                (
                    npc
                    for npc in current_node.npcs
                    if npc.npc_id == npc_ref or npc.name == npc_ref
                ),
                None,
            )
            if target_npc is None:
                if len(current_node.npcs) == 1 and not npc_ref.strip():
                    target_npc = current_node.npcs[0]
                else:
                    raise ValueError(f"当前区域【{current_node.node_name}】没有名为「{npc_ref}」的可对话 NPC")

            if not target_npc.is_alive:
                raise ValueError(f"【{target_npc.name}】已经死亡，无法与其对话")

            new_version = world["version"] + 1
            payload = {
                "action": "talk_npc",
                "player_id": player.entity_id,
                "node_id": current_node.node_id,
                "npc_id": target_npc.npc_id,
                "npc_name": target_npc.name,
                "npc_role": target_npc.role,
                "npc_description": target_npc.description,
                "dialogue_hint": target_npc.dialogue_hint,
                "topic": topic.strip(),
            }
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                events=[(new_version, "talk_npc", payload)],
            )
            return {"version": new_version, **payload}
