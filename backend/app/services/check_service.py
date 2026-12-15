"""自由属性检定与 NPC 对话服务模块。"""

import random
from typing import Any

from app.core.dice import CheckOutcome
from app.core.models import Entity, EventType, StatusEffect, VALID_ATTRS

# 不同风险等级在自由检定失败时的确定性代价
RISK_HP_PENALTY = {
    "low": {"failure": 0, "critical_failure": 5},
    "medium": {"failure": 8, "critical_failure": 15},
    "high": {"failure": 15, "critical_failure": 25},
}


class CheckNpcMixin:
    """自由属性检定与确定性 NPC 对话原语。"""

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
        """自由属性检定原语：确定性风险裁定、状态衰减与单事务原子提交。"""
        if attr_name not in VALID_ATTRS:
            raise ValueError(f"不支持的属性名: {attr_name}，可选: {', '.join(VALID_ATTRS)}")

        world, current_node, player = self._load_active_context(player_id)
        evt = current_node.active_event
        if current_node.event_resolved or evt is None:
            raise ValueError(f"【{current_node.node_name}】的随机事件已经结束，不会重复触发，请前往其他区域")

        # 风险等级完全由规则引擎根据事件类型与节点难度裁定
        risk_level = self._determine_risk_level(evt.event_type, current_node.difficulty)

        is_combat = evt.event_type == EventType.COMBAT
        is_encounter = evt.event_type == EventType.ENCOUNTER

        node_enemy_map = self._load_node_enemies(current_node) if is_combat else {}
        node_enemies: list[Entity] = list(node_enemy_map.values())
        alive_enemies = [e for e in node_enemies if e.is_alive]

        newly_applied_player_statuses: set[str] = set()
        newly_applied_enemy_statuses: dict[str, set[str]] = {}
        faster_enemies: list[Entity] = []
        slower_enemies: list[Entity] = []
        enemy_turns: list[dict[str, Any]] = []
        initiative_order: list[str] = []

        if is_combat and alive_enemies:
            faster_enemies, slower_enemies, initiative_order = self._split_initiative(
                player, alive_enemies
            )
            enemy_turns.extend(
                self._run_enemy_phase(
                    faster_enemies,
                    player,
                    current_node.difficulty,
                    newly_applied_player_statuses=newly_applied_player_statuses,
                    newly_applied_enemy_statuses=newly_applied_enemy_statuses,
                )
            )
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

        if player.is_alive:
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
                if is_encounter:
                    player.stress = min(player.max_stress, player.stress + 10)
            elif outcome == CheckOutcome.CRITICAL_FAILURE:
                loss = RISK_HP_PENALTY[risk_level]["critical_failure"]
                hp_delta = -loss
                player.hp = max(0, player.hp - loss)
                if is_encounter or risk_level == "high":
                    player.stress = min(player.max_stress, player.stress + 16)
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
        newly_killed: list[Entity] = []
        dropped_loot: list[dict] = []
        loot_error: str | None = None
        learned_skill: dict | None = None
        pending_skill: dict | None = None
        victory_now = False
        event_resolved_now = False

        if is_combat:
            alive_before_turn = [
                e
                for e in node_enemies
                if e.is_alive or any(t.get("attacker_id") == e.entity_id for t in enemy_turns)
            ]
            if player.is_alive and slower_enemies:
                enemy_turns.extend(
                    self._run_enemy_phase(
                        slower_enemies,
                        player,
                        current_node.difficulty,
                        newly_applied_player_statuses=newly_applied_player_statuses,
                        newly_applied_enemy_statuses=newly_applied_enemy_statuses,
                    )
                )
            for en in node_enemies:
                self._tick_status_effects(
                    en, skip_names=newly_applied_enemy_statuses.get(en.entity_id)
                )
            entities_to_save.extend(node_enemies)
            was_resolved = current_node.event_resolved
            (
                newly_killed,
                dropped_loot,
                loot_error,
                learned_skill,
                pending_skill,
                victory_now,
            ) = self._settle_combat_kills_and_victory(
                world=world,
                current_node=current_node,
                evt=evt,
                player=player,
                alive_before=alive_before_turn,
                node_enemy_map=node_enemy_map,
                kill_context_prefix=f"玩家在【{current_node.node_name}】战斗中尝试「{intent_summary or attr_name}」期间",
            )
            if not was_resolved and current_node.event_resolved:
                event_resolved_now = True

        self._tick_status_effects(player, skip_names=newly_applied_player_statuses)

        # 遭遇事件无论成功还是失败，都会推进并结算事件（防止无限原地重试）
        if evt.event_type == EventType.ENCOUNTER and not is_success:
            evt.resolved = True
            evt.resolution_summary = f"检定失败（HP {hp_delta}），事件已收场"
            current_node.active_event = evt
            current_node.event_resolved = True
            event_resolved_now = True

        # 仅遭遇事件成功时发放战利品与技能领悟（城镇 REST 节点禁止零风险无限刷掉落或提前关闭整备面板）
        if evt.event_type == EventType.ENCOUNTER and is_success:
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
        elif evt.event_type == EventType.REST and is_success and player.is_alive:
            player.stress = max(0, player.stress - 5)

        new_version = world["version"] + 1
        updated_meta = self._build_updated_meta(world, player, victory_now)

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
            "initiative_order": initiative_order,
            "event_resolved": current_node.event_resolved,
            "event_resolved_now": event_resolved_now,
            "combat_ended": bool(current_node.event_resolved) if is_combat else False,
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
        for dead_enemy in newly_killed:
            new_version += 1
            events_to_append.append(
                (
                    new_version,
                    "entity_died",
                    {"entity_id": dead_enemy.entity_id, "killed_by": player.entity_id},
                )
            )
        new_version = self._append_victory_event(
            events_to_append, new_version, victory_now, player, current_node, updated_meta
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
        """确定性 NPC 对话原语：守住铁律——死人（已阵亡 NPC 或敌人）绝不可对话或复活。"""
        with self._lock:
            world, current_node, player = self._load_active_context(player_id)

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
