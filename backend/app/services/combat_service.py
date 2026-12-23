from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
import random
import threading
import time
from typing import Any

from app.core.dice import CheckOutcome
from app.core.models import (
    EnemyIntent,
    Entity,
    EventType,
    Item,
    MapNode,
    NodeEvent,
    Skill,
    StatusEffect,
)
from app.services.rules.combat_rules import (
    COMBAT_ATTACK_ATTRS,
    DEFEND_DAMAGE_MULTIPLIER,
    DEFEND_MP_GAIN,
    DEFEND_STRESS_RELIEF,
    ENEMY_SPELL_MP_COST,
    SPELL_MP_COST,
    apply_offensive_skill_synergy,
    build_enemy_intent as _rule_build_enemy_intent,
    choose_enemy_intent as _rule_choose_enemy_intent,
    compute_evasion_modifier as _rule_compute_evasion_modifier,
    resolve_enemy_attack as _rule_resolve_enemy_attack,
    run_enemy_phase as _rule_run_enemy_phase,
    split_initiative as _rule_split_initiative,
)
from app.core.scenario_models import ScenarioConfig
from app.services.rules.entity_rules import (
    reset_combat_skill_state as _rule_reset_combat_skill_state,
    tick_skill_cooldowns as _rule_tick_skill_cooldowns,
)
from app.services.scenario_service import (
    evaluate_quests,
    has_eligible_boss_ending,
)


_PREFETCH_TTL_SECONDS = 1800.0


@dataclass
class _CombatRewardPrefetch:
    """战斗节点后台预生成缓存条目（战利品池 + 技能 3 选 1 候选池）"""

    loot_future: Future[tuple[list[Item], str | None]] | None = None
    skill_future: Future[list[Skill]] | None = None
    loot_consumed: int = 0
    created_at: float = field(default_factory=time.monotonic)


class CombatMixin:
    """战斗回合裁决模块：编排防御、技能连携、攻击交换与战后结算（纯数学与 AI 规则委托至 rules/combat_rules.py）"""

    def _ensure_reward_runtime(self) -> tuple[ThreadPoolExecutor, threading.Lock, dict[tuple[str, str], _CombatRewardPrefetch]]:
        executor = getattr(self, "_reward_executor", None)
        if executor is None:
            executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="combat-reward")
            self._reward_executor = executor
        lock = getattr(self, "_prefetch_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._prefetch_lock = lock
        cache = getattr(self, "_combat_reward_cache", None)
        if cache is None:
            cache = {}
            self._combat_reward_cache = cache
        return executor, lock, cache

    def _clear_combat_reward_cache(self, cache_key: tuple[str, str] | None = None) -> None:
        """清理战斗奖励预生成缓存（开新局/重置时全清，单场战斗结束后按节点清理）"""
        _, lock, cache = self._ensure_reward_runtime()
        with lock:
            if cache_key is None:
                cache.clear()
            else:
                cache.pop(cache_key, None)

    def prefetch_combat_rewards(
        self,
        *,
        world_meta: dict[str, Any],
        node: MapNode,
        player: Entity,
        enemies: list[Entity],
    ) -> None:
        """进入战斗节点或首回合后，在后台线程池异步预生成战利品与技能候选池（完全在 self._lock 之外运行）"""
        if self.llm_provider is None:
            return
        evt = node.active_event
        if evt is None or evt.event_type != EventType.COMBAT or node.event_resolved:
            return
        if node.is_boss_node or not player.is_alive:
            return
        alive_enemies = [e for e in enemies if e.is_alive]
        if not alive_enemies:
            return

        world_id = str(world_meta.get("world_id") or "default")
        cache_key = (world_id, node.node_id)
        executor, lock, cache = self._ensure_reward_runtime()

        now = time.monotonic()
        with lock:
            existing = cache.get(cache_key)
            if existing is not None and (now - existing.created_at) < _PREFETCH_TTL_SECONDS:
                return
            entry = _CombatRewardPrefetch(created_at=now)
            cache[cache_key] = entry

        # 复制不可变上下文，避免后台线程接触任何可变实体状态
        meta_copy = dict(world_meta)
        is_elite = node.risk_level == "elite" or node.special_tag == "elite"
        fortune_val = player.get_effective_attributes().fortune + (15 if is_elite else 0)
        enemy_names = "、".join(e.name for e in alive_enemies)
        loot_count = 2 * len(alive_enemies)
        loot_context = f"玩家在【{node.node_name}】击败了敌人「{enemy_names}」"
        owned_roles = {s.synergy_role for s in player.skills}
        existing_skill_names = [s.name for s in player.skills] + [s.name for s in player.pending_skills]

        entry.loot_future = executor.submit(
            self._generate_loot_items_only,
            meta_copy,
            fortune_val,
            loot_count,
            loot_context,
        )
        entry.skill_future = executor.submit(
            self._build_combat_skill_choices,
            owned_roles=owned_roles,
            existing_names=existing_skill_names,
            world_meta=meta_copy,
            node_name=node.node_name,
            killed_names=enemy_names,
        )

    @staticmethod
    def _choose_enemy_intent(enemy: Entity) -> str:
        return _rule_choose_enemy_intent(enemy)

    @staticmethod
    def _compute_evasion_modifier(attacker: Entity, defender: Entity) -> int:
        return _rule_compute_evasion_modifier(attacker, defender)

    def _build_enemy_intent(
        self, enemy: Entity, player: Entity | None = None
    ) -> EnemyIntent:
        return _rule_build_enemy_intent(
            enemy, player, choose_intent_fn=self._choose_enemy_intent
        )

    def _resolve_enemy_attack(
        self,
        enemy: Entity,
        player: Entity,
        difficulty: int,
        *,
        damage_mult: float = 1.0,
        newly_applied_player_statuses: set[str] | None = None,
        newly_applied_enemy_statuses: dict[str, set[str]] | None = None,
    ) -> dict[str, Any]:
        return _rule_resolve_enemy_attack(
            enemy,
            player,
            difficulty,
            damage_mult=damage_mult,
            newly_applied_player_statuses=newly_applied_player_statuses,
            newly_applied_enemy_statuses=newly_applied_enemy_statuses,
            roll_fn=self._roll_check,
            choose_intent_fn=self._choose_enemy_intent,
        )

    @staticmethod
    def _split_initiative(
        player: Entity, alive_enemies: list[Entity]
    ) -> tuple[list[Entity], list[Entity], list[str]]:
        return _rule_split_initiative(player, alive_enemies)

    def _run_enemy_phase(
        self,
        enemies: list[Entity],
        player: Entity,
        difficulty: int,
        *,
        damage_mult: float = 1.0,
        newly_applied_player_statuses: set[str] | None = None,
        newly_applied_enemy_statuses: dict[str, set[str]] | None = None,
    ) -> list[dict[str, Any]]:
        return _rule_run_enemy_phase(
            enemies,
            player,
            difficulty,
            damage_mult=damage_mult,
            newly_applied_player_statuses=newly_applied_player_statuses,
            newly_applied_enemy_statuses=newly_applied_enemy_statuses,
            roll_fn=self._roll_check,
            choose_intent_fn=self._choose_enemy_intent,
        )

    @staticmethod
    def _tick_skill_cooldowns(entity: Entity, skip_skill_id: str | None = None) -> None:
        _rule_tick_skill_cooldowns(entity, skip_skill_id=skip_skill_id)

    @staticmethod
    def _reset_combat_skill_state(entity: Entity) -> None:
        _rule_reset_combat_skill_state(entity)

    def _settle_combat_kills_and_victory(
        self,
        *,
        world: dict[str, Any],
        current_node: MapNode,
        evt: NodeEvent,
        player: Entity,
        alive_before: list[Entity],
        node_enemy_map: dict[str, Entity],
        kill_context_prefix: str,
    ) -> tuple[list[Entity], list[dict], str | None, dict | None, dict | None, bool]:
        """统一结算本回合击败敌人后的金币、战利品、技能三选一与通关状态"""
        newly_killed = [e for e in alive_before if not e.is_alive]
        dropped_loot: list[dict] = []
        loot_error: str | None = None
        learned_skill: dict | None = None
        pending_skill: dict | None = None

        all_dead = bool(node_enemy_map) and all(not e.is_alive for e in node_enemy_map.values())
        victory_now = False
        is_elite = current_node.risk_level == "elite" or current_node.special_tag == "elite"
        world_meta = world.get("meta") or {}
        if all_dead and not current_node.event_resolved:
            evt.resolved = True
            current_node.active_event = evt
            current_node.event_resolved = True
            self._reset_combat_skill_state(player)
            if current_node.is_boss_node and player.is_alive:
                raw_scenario = world_meta.get("scenario_config")
                raw_runtime = world_meta.get("scenario_runtime")
                if isinstance(raw_scenario, dict) and isinstance(raw_runtime, dict):
                    sc_cfg = ScenarioConfig.model_validate(raw_scenario)
                    boss_end = has_eligible_boss_ending(raw_runtime, sc_cfg)
                    if boss_end is not None:
                        victory_now = True
                        raw_runtime["ending_id"] = boss_end.id
                        raw_runtime["pending_event"] = None
                        raw_runtime["quests"] = evaluate_quests(
                            sc_cfg,
                            set(raw_runtime.get("flags") or []),
                            game_ended=True,
                        )
                        world["meta"] = {**world_meta, "scenario_runtime": raw_runtime}
                else:
                    victory_now = True

        # 击败敌人发放远征金币（普通 +25 / 精英 +55 / 首领 +100）
        if newly_killed and player.is_player and player.is_alive:
            per_kill_gold = 100 if current_node.is_boss_node else (55 if is_elite else 25)
            player.gold += per_kill_gold * len(newly_killed)

        # 仅在玩家存活且非 Boss 通关时掉落异形战利品与技能三选一
        world_meta = world.get("meta") or {}
        world_id = str(world_meta.get("world_id") or "default")
        cache_key = (world_id, current_node.node_id)

        need_loot = bool(newly_killed and player.is_player and player.is_alive and not victory_now)
        need_skill = False
        if all_dead and not victory_now and newly_killed and player.is_player and player.is_alive:
            chance = 1.0 if (is_elite or len(player.skills) < 2) else 0.55
            need_skill = random.random() <= chance

        if need_loot or need_skill:
            executor, lock, cache = self._ensure_reward_runtime()
            with lock:
                cached_entry = cache.get(cache_key)
                if (
                    cached_entry is not None
                    and (time.monotonic() - cached_entry.created_at) >= _PREFETCH_TTL_SECONDS
                ):
                    cache.pop(cache_key, None)
                    cached_entry = None

            killed_names = "、".join(e.name for e in newly_killed)
            loot_count = 2 * len(newly_killed)
            fortune_val = player.get_effective_attributes().fortune + (15 if is_elite else 0)
            context_desc = f"{kill_context_prefix}击败了敌人「{killed_names}」"

            # 优先复用后台预生成的 Future；未命中时将战利品与技能并发提交到线程池
            loot_future: Future[tuple[list[Item], str | None]] | None = None
            from_prefetched_loot = False
            if need_loot:
                if cached_entry is not None and cached_entry.loot_future is not None:
                    loot_future = cached_entry.loot_future
                    from_prefetched_loot = True
                elif self.llm_provider is not None:
                    loot_future = executor.submit(
                        self._generate_loot_items_only,
                        dict(world_meta),
                        fortune_val,
                        loot_count,
                        context_desc,
                    )

            skill_future: Future[list[Skill]] | None = None
            if need_skill:
                if cached_entry is not None and cached_entry.skill_future is not None:
                    skill_future = cached_entry.skill_future
                else:
                    owned_roles = {s.synergy_role for s in player.skills}
                    existing_names = [s.name for s in player.skills] + [
                        s.name for s in player.pending_skills
                    ]
                    skill_future = executor.submit(
                        self._build_combat_skill_choices,
                        owned_roles=owned_roles,
                        existing_names=existing_names,
                        world_meta=dict(world_meta),
                        node_name=current_node.node_name,
                        killed_names=killed_names,
                    )

            if loot_future is not None:
                try:
                    raw_loot_items, loot_error = loot_future.result()
                except Exception as err:
                    raw_loot_items, loot_error = [], f"战利品生成失败（已安全跳过）：{err}"

                if from_prefetched_loot and cached_entry is not None:
                    start_idx = cached_entry.loot_consumed
                    loot_items = raw_loot_items[start_idx : start_idx + loot_count]
                    cached_entry.loot_consumed = start_idx + len(loot_items)
                else:
                    loot_items = raw_loot_items

                if loot_items:
                    self._persist_loot_items(world_id, loot_items)
                    player.inventory.pending_loot.extend(loot_items)
                    dropped_loot = [i.model_dump(mode="json") for i in loot_items]

            if skill_future is not None:
                try:
                    raw_choices = skill_future.result()
                except Exception:
                    raw_choices = []
                if raw_choices:
                    existing_set = {s.name for s in player.skills} | {
                        s.name for s in player.pending_skills
                    }
                    player.skill_reward_choices = self._dedupe_skill_choices(
                        raw_choices, existing_set
                    )

        if all_dead or victory_now:
            self._clear_combat_reward_cache(cache_key)
        elif player.is_player and player.is_alive and not current_node.is_boss_node:
            # 若通过奇遇/非 move_to 入口进入战斗，首回合结束时自动补发后台预生成
            self.prefetch_combat_rewards(
                world_meta=world_meta,
                node=current_node,
                player=player,
                enemies=list(node_enemy_map.values()),
            )

        return newly_killed, dropped_loot, loot_error, learned_skill, pending_skill, victory_now

    def defend(self, player_id: str = "player_1") -> dict:
        """防守架势（杀戮尖塔核心战术动作）：本回合受击伤害减半、恢复 MP、降低压力，并执行敌人明牌意图。"""
        with self._lock:
            world, current_node, player = self._load_active_context(player_id)

            evt = current_node.active_event
            if evt is None or evt.event_type != EventType.COMBAT or current_node.event_resolved:
                raise ValueError(f"当前位于【{current_node.node_name}】，没有进行中的战斗，无需防守架势")

            node_enemy_map = self._load_node_enemies(current_node)
            alive_before = [e for e in node_enemy_map.values() if e.is_alive]
            if not alive_before:
                raise ValueError("当前节点没有存活的敌人")

            healed_mp = min(player.max_mp - player.mp, DEFEND_MP_GAIN)
            player.mp += healed_mp
            stress_before = player.stress
            player.stress = max(0, player.stress - DEFEND_STRESS_RELIEF)
            stress_delta = player.stress - stress_before

            newly_applied_player_statuses: set[str] = set()
            newly_applied_enemy_statuses: dict[str, set[str]] = {}
            enemy_turns = self._run_enemy_phase(
                alive_before,
                player,
                current_node.difficulty,
                damage_mult=DEFEND_DAMAGE_MULTIPLIER,
                newly_applied_player_statuses=newly_applied_player_statuses,
                newly_applied_enemy_statuses=newly_applied_enemy_statuses,
            )

            self._tick_status_effects(player, skip_names=newly_applied_player_statuses)
            for en in node_enemy_map.values():
                self._tick_status_effects(
                    en, skip_names=newly_applied_enemy_statuses.get(en.entity_id)
                )
            self._tick_skill_cooldowns(player)
            player.combat_item_used_this_turn = False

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
                alive_before=alive_before,
                node_enemy_map=node_enemy_map,
                kill_context_prefix=f"玩家在【{current_node.node_name}】采取防守架势期间",
            )

            updated_meta = self._build_updated_meta(world, player, victory_now)
            new_version = world["version"] + 1
            payload: dict[str, Any] = {
                "action": "defend",
                "player_id": player.entity_id,
                "healed_mp": healed_mp,
                "stress_delta": stress_delta,
                "enemy_turns": enemy_turns,
                "dropped_loot": dropped_loot,
                "loot_error": loot_error,
                "learned_skill": learned_skill,
                "pending_skill": pending_skill,
                "player_hp": player.hp,
                "player_mp": player.mp,
                "player_is_alive": player.is_alive,
                "combat_ended": current_node.event_resolved,
                "victory": victory_now,
            }
            events_to_append: list[tuple[int, str, dict[str, Any]]] = [
                (new_version, "defend", payload)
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
                entities=[player, *node_enemy_map.values()],
                nodes=[current_node],
                events=events_to_append,
                meta=updated_meta,
            )
            return {"version": new_version, **payload}

    def _resolve_combat_exchange(
        self,
        *,
        world: dict[str, Any],
        current_node: MapNode,
        evt: NodeEvent,
        attacker: Entity,
        defender: Entity,
        node_enemy_map: dict[str, Entity],
        attr_name: str,
        skill: Skill | None = None,
        mp_cost: int = 0,
    ) -> dict[str, Any]:
        """统一裁决「普通攻击 / 敌方目标技能」的完整回合：先攻、玩家行动、敌人反击、状态结算、掉落与通关"""
        alive_before = [e for e in node_enemy_map.values() if e.is_alive]
        faster_enemies, slower_enemies, initiative_order = self._split_initiative(
            attacker, alive_before
        )

        newly_applied_player_statuses: set[str] = set()
        newly_applied_enemy_statuses: dict[str, set[str]] = {}
        pre_enemy_turns = self._run_enemy_phase(
            faster_enemies,
            attacker,
            current_node.difficulty,
            newly_applied_player_statuses=newly_applied_player_statuses,
            newly_applied_enemy_statuses=newly_applied_enemy_statuses,
        )

        # 若原定目标在先攻反噬中自尽，自动转火场上其余存活敌人，避免白白跳过玩家回合
        if attacker.is_alive and not defender.is_alive:
            next_target = next((e for e in alive_before if e.is_alive), None)
            if next_target is not None:
                defender = next_target

        serializable_roll: dict[str, Any] | None = None
        damage = 0
        backlash_damage = 0
        spent_mp = 0
        applied_debuff: dict[str, Any] | None = None
        synergy_triggered: dict[str, Any] | None = None
        player_acted = False

        if attacker.is_alive and defender.is_alive:
            player_acted = True
            spent_mp = mp_cost
            if spent_mp > 0:
                attacker.mp = max(0, attacker.mp - spent_mp)
            atk_stat = getattr(attacker.get_effective_attributes(), attr_name)
            def_eff = defender.get_effective_attributes()

            # 委托纯规则计算进攻类技能连携收益（引爆 detonate / 追击 echo）
            synergy_dmg_mult, synergy_diff_bonus, synergy_triggered = (
                apply_offensive_skill_synergy(attacker, defender, skill)
            )

            pierce = skill.pierce_tolerance if skill is not None else (attr_name == "intelligence")
            evasion_mod = 0 if pierce else self._compute_evasion_modifier(attacker, defender)
            eff_diff = max(0, current_node.difficulty + evasion_mod + synergy_diff_bonus)
            roll_res = self._roll_check(
                atk_stat,
                extra_dice=attacker.extra_dice,
                difficulty=eff_diff,
            )
            outcome = roll_res["outcome"]
            serializable_roll = {
                **roll_res,
                "actor_name": f"{attacker.name}({skill.name})" if skill is not None else attacker.name,
                "attr_name": attr_name,
                "outcome": outcome.value,
            }

            if skill is not None:
                resist = def_eff.will // 5 if pierce else def_eff.tolerance // 4
                base_damage = max(8, atk_stat // 2 - resist + int(skill.damage_bonus))
                hard_success_penalty = 4
            elif attr_name == "intelligence":
                base_damage = max(10, atk_stat // 2 - def_eff.will // 5 + 4)
                hard_success_penalty = 5
            else:
                base_damage = max(8, atk_stat // 2 - def_eff.tolerance // 4)
                hard_success_penalty = 5

            if outcome == CheckOutcome.CRITICAL_SUCCESS:
                damage = base_damage + 10
            elif outcome == CheckOutcome.SUCCESS:
                damage = base_damage
            elif outcome == CheckOutcome.HARD_SUCCESS:
                damage = max(1, base_damage - hard_success_penalty)
            elif outcome == CheckOutcome.CRITICAL_FAILURE:
                backlash_damage = 5
                attacker.hp = max(0, attacker.hp - backlash_damage)
                if attacker.hp == 0:
                    attacker.is_alive = False

            if damage > 0 and synergy_dmg_mult > 1.0:
                damage = int(round(damage * synergy_dmg_mult))

            if damage > 0:
                defender.hp = max(0, defender.hp - damage)
                if defender.hp == 0:
                    defender.is_alive = False

            if (
                skill is not None
                and outcome
                in (
                    CheckOutcome.CRITICAL_SUCCESS,
                    CheckOutcome.SUCCESS,
                    CheckOutcome.HARD_SUCCESS,
                )
                and defender.is_alive
                and skill.status_modifier
            ):
                st_name = skill.status_name or skill.name
                dur = skill.status_duration + (
                    1 if outcome == CheckOutcome.CRITICAL_SUCCESS else 0
                )
                st = StatusEffect(
                    name=st_name,
                    modifier=dict(skill.status_modifier),
                    duration=dur,
                )
                self._apply_status_effect(defender, st)
                newly_applied_enemy_statuses.setdefault(defender.entity_id, set()).add(st.name)
                applied_debuff = {
                    "target_id": defender.entity_id,
                    "target_name": defender.name,
                    "name": st.name,
                    "modifier": st.modifier,
                    "duration": dur,
                }

        post_enemy_turns = (
            self._run_enemy_phase(
                slower_enemies,
                attacker,
                current_node.difficulty,
                newly_applied_player_statuses=newly_applied_player_statuses,
                newly_applied_enemy_statuses=newly_applied_enemy_statuses,
            )
            if attacker.is_alive
            else []
        )
        enemy_turns = pre_enemy_turns + post_enemy_turns

        self._tick_status_effects(attacker, skip_names=newly_applied_player_statuses)
        for en in node_enemy_map.values():
            self._tick_status_effects(
                en, skip_names=newly_applied_enemy_statuses.get(en.entity_id)
            )
        if skill is not None and player_acted:
            skill.current_cooldown = skill.cooldown
            attacker.last_skill_id = skill.skill_id
        self._tick_skill_cooldowns(
            attacker, skip_skill_id=skill.skill_id if (skill is not None and player_acted) else None
        )
        attacker.combat_item_used_this_turn = False

        kill_prefix = (
            f"玩家在【{current_node.node_name}】用【{skill.name}】"
            if skill is not None
            else f"玩家在【{current_node.node_name}】"
        )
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
            player=attacker,
            alive_before=alive_before,
            node_enemy_map=node_enemy_map,
            kill_context_prefix=kill_prefix,
        )

        updated_meta = self._build_updated_meta(world, attacker, victory_now)
        new_version = world["version"] + 1
        event_payload: dict[str, Any] = {
            "attacker_id": attacker.entity_id,
            "defender_id": defender.entity_id,
            "defender_name": defender.name,
            "attr_name": attr_name,
            "mp_cost": spent_mp,
            "initiative_order": initiative_order,
            "player_acted": player_acted,
            "damage": damage,
            "backlash_damage": backlash_damage,
            "enemy_turns": enemy_turns,
            "dropped_loot": dropped_loot,
            "loot_error": loot_error,
            "learned_skill": learned_skill,
            "pending_skill": pending_skill,
            "attacker_hp": attacker.hp,
            "attacker_mp": attacker.mp,
            "attacker_is_alive": attacker.is_alive,
            "defender_hp": defender.hp,
            "defender_is_alive": defender.is_alive,
            "combat_ended": current_node.event_resolved,
            "victory": victory_now,
        }
        if skill is not None:
            event_payload["action"] = "cast_skill"
            event_payload["skill_id"] = skill.skill_id
            event_payload["skill_name"] = skill.name
            event_payload["applied_effect"] = applied_debuff
            event_payload["synergy_triggered"] = synergy_triggered
        if serializable_roll is not None:
            event_payload["attack_result"] = serializable_roll

        event_type = "cast_skill" if skill is not None else "attack"
        events_to_append: list[tuple[int, str, dict[str, Any]]] = [
            (new_version, event_type, event_payload)
        ]
        for dead_enemy in newly_killed:
            new_version += 1
            events_to_append.append(
                (
                    new_version,
                    "entity_died",
                    {"entity_id": dead_enemy.entity_id, "killed_by": attacker.entity_id},
                )
            )
        new_version = self._append_victory_event(
            events_to_append, new_version, victory_now, attacker, current_node, updated_meta
        )

        self.store.commit_turn(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
            expected_version=world["version"],
            entities=[attacker, *node_enemy_map.values()],
            nodes=[current_node],
            events=events_to_append,
            meta=updated_meta,
        )
        return {"version": new_version, **event_payload}

    def attack(
        self,
        attacker_id: str,
        defender_id: str,
        attr_name: str = "strength",
    ) -> dict:
        with self._lock:
            return self._attack_impl(
                attacker_id=attacker_id,
                defender_id=defender_id,
                attr_name=attr_name,
            )

    def _attack_impl(
        self,
        attacker_id: str,
        defender_id: str,
        attr_name: str = "strength",
    ) -> dict:
        """完整战斗回合：敏捷先攻 + 闪避修正 + 玩家攻击（法术耗蓝）+ 敌人多意图反击 + 通关/领悟技能判定"""
        if attr_name not in COMBAT_ATTACK_ATTRS:
            raise ValueError(
                f"战斗攻击仅支持 {', '.join(COMBAT_ATTACK_ATTRS)}（力量/敏捷/智力），不允许使用 {attr_name} 发动攻击"
            )

        world = self.store.get_world()
        if world is None:
            raise RuntimeError("世界尚未初始化")

        current_node = self.store.get_node(world["current_node_id"])
        attacker = self.store.get_entity(attacker_id)
        if attacker is None or current_node is None:
            raise ValueError("攻击者或当前节点不存在")
        self._ensure_game_active(world, attacker)

        mp_cost = SPELL_MP_COST if attr_name == "intelligence" else 0
        if mp_cost > 0 and attacker.mp < mp_cost:
            raise ValueError(
                f"魔力不足（施放智力/法术攻击需要 {SPELL_MP_COST} MP，当前仅剩 {attacker.mp} MP）"
            )

        evt = current_node.active_event
        if evt is None or evt.event_type != EventType.COMBAT or current_node.event_resolved:
            raise ValueError(f"当前位于【{current_node.node_name}】，当前没有进行中的战斗事件")
        if defender_id not in current_node.enemy_ids:
            raise ValueError(f"目标敌人不在当前节点【{current_node.node_name}】中，无法攻击")

        node_enemy_map = self._load_node_enemies(current_node)
        defender = node_enemy_map.get(defender_id)
        if defender is None:
            raise ValueError("目标敌人不存在")
        if not defender.is_alive:
            raise ValueError(f"{defender.name}已死亡，无法再次攻击")

        return self._resolve_combat_exchange(
            world=world,
            current_node=current_node,
            evt=evt,
            attacker=attacker,
            defender=defender,
            node_enemy_map=node_enemy_map,
            attr_name=attr_name,
            skill=None,
            mp_cost=mp_cost,
        )
