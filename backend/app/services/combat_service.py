import random
from typing import Any

from app.core.dice import CheckOutcome
from app.core.models import (
    EnemyIntent,
    Entity,
    EventType,
    MapNode,
    NodeEvent,
    Skill,
    StatusEffect,
)


COMBAT_ATTACK_ATTRS = ("strength", "dexterity", "intelligence")
SPELL_MP_COST = 10
ENEMY_SPELL_MP_COST = 10


class CombatMixin:
    """战斗回合裁决模块：多意图敌人 AI、六维属性全链路联动与 Boss 通关判定"""

    @staticmethod
    def _choose_enemy_intent(enemy: Entity) -> str:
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

    @staticmethod
    def _compute_evasion_modifier(attacker: Entity, defender: Entity) -> int:
        """敏捷差决定闪避修正：削弱敌人敏捷会直接降低玩家攻击难度，反之高敏捷敌人更难命中"""
        atk_dex = attacker.get_effective_attributes().dexterity
        def_dex = defender.get_effective_attributes().dexterity
        return max(-10, min(15, (def_dex - atk_dex) // 3))

    def _build_enemy_intent(
        self, enemy: Entity, player: Entity | None = None
    ) -> EnemyIntent:
        """为存活敌人预生成下一回合的明牌意图与预计伤害（杀戮尖塔式战术预告）"""
        intent = self._choose_enemy_intent(enemy)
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
        """单个存活敌人的多样化确定性行动回合（严格执行上回合预告的 next_intent，并在结束后刷新下回合意图）"""
        eff = enemy.get_effective_attributes()
        base = enemy.attributes
        player_eff = player.get_effective_attributes()
        if enemy.next_intent is not None:
            intent = enemy.next_intent.action_type
            if intent == "spell_cast" and enemy.mp < ENEMY_SPELL_MP_COST:
                intent = self._choose_enemy_intent(enemy)
        else:
            intent = self._choose_enemy_intent(enemy)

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
            eff_diff = max(0, difficulty + extra_diff + self._compute_evasion_modifier(enemy, player))
            res = self._roll_check(stat_val, extra_dice=enemy.extra_dice, difficulty=eff_diff)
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
            eff_diff = max(0, difficulty + extra_diff + self._compute_evasion_modifier(enemy, player))
            res = self._roll_check(stat_val, extra_dice=enemy.extra_dice, difficulty=eff_diff)
            outcome = res["outcome"]
            base_dmg = max(6, stat_val // 2 - player_eff.tolerance // 5)
            if outcome == CheckOutcome.CRITICAL_SUCCESS:
                damage = base_dmg + 6
                eff_obj = StatusEffect(name="失衡", modifier={"dexterity": -8}, duration=2)
                self._apply_status_effect(player, eff_obj)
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
            res = self._roll_check(stat_val, extra_dice=enemy.extra_dice, difficulty=eff_diff)
            outcome = res["outcome"]
            base_dmg = max(8, stat_val // 2 - player_eff.will // 5 + 3)
            if outcome == CheckOutcome.CRITICAL_SUCCESS:
                damage = base_dmg + 7
                eff_obj = StatusEffect(name="魔力灼烧", modifier={"intelligence": -8}, duration=2)
                self._apply_status_effect(player, eff_obj)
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
            res = self._roll_check(stat_val, extra_dice=enemy.extra_dice, difficulty=eff_diff)
            outcome = res["outcome"]
            if outcome == CheckOutcome.CRITICAL_SUCCESS:
                damage = 5
                eff_obj = StatusEffect(
                    name="震慑", modifier={"strength": -10, "will": -8}, duration=2
                )
                self._apply_status_effect(player, eff_obj)
                if newly_applied_player_statuses is not None:
                    newly_applied_player_statuses.add(eff_obj.name)
                applied_status = eff_obj.name
            elif outcome in (CheckOutcome.SUCCESS, CheckOutcome.HARD_SUCCESS):
                eff_obj = StatusEffect(name="震慑", modifier={"strength": -6}, duration=2)
                self._apply_status_effect(player, eff_obj)
                if newly_applied_player_statuses is not None:
                    newly_applied_player_statuses.add(eff_obj.name)
                applied_status = eff_obj.name
            elif outcome == CheckOutcome.CRITICAL_FAILURE:
                eff_obj = StatusEffect(name="士气溃散", modifier={"will": -8}, duration=2)
                self._apply_status_effect(enemy, eff_obj)
                if newly_applied_enemy_statuses is not None:
                    newly_applied_enemy_statuses.setdefault(enemy.entity_id, set()).add(eff_obj.name)
                applied_status = eff_obj.name

        else:  # guard_recover
            action_label = "重整架势"
            used_attr = "tolerance"
            stat_val = eff.tolerance
            eff_diff = max(0, difficulty + extra_diff)
            res = self._roll_check(stat_val, extra_dice=enemy.extra_dice, difficulty=eff_diff)
            outcome = res["outcome"]
            if outcome == CheckOutcome.CRITICAL_SUCCESS:
                healed_hp = min(enemy.max_hp - enemy.hp, max(10, stat_val // 3))
                enemy.hp += healed_hp
                eff_obj = StatusEffect(name="架势稳固", modifier={"tolerance": 10}, duration=2)
                self._apply_status_effect(enemy, eff_obj)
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

        # 为仍存活的敌人预生成下一回合明牌意图
        enemy.next_intent = self._build_enemy_intent(enemy, player) if enemy.is_alive else None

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

    @staticmethod
    def _split_initiative(
        player: Entity, alive_enemies: list[Entity]
    ) -> tuple[list[Entity], list[Entity], list[str]]:
        """按有效敏捷划分先攻/后手敌人并生成展示用先攻序列"""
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
        """按有效敏捷从高到低依次执行存活敌人的行动回合"""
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
                self._resolve_enemy_attack(
                    enemy,
                    player,
                    difficulty,
                    damage_mult=damage_mult,
                    newly_applied_player_statuses=newly_applied_player_statuses,
                    newly_applied_enemy_statuses=newly_applied_enemy_statuses,
                )
            )
        return turns

    @staticmethod
    def _tick_skill_cooldowns(entity: Entity, skip_skill_id: str | None = None) -> None:
        """回合结束时令所有技能冷却 -1（跳过本回合刚刚施放的技能）"""
        for sk in entity.skills:
            if skip_skill_id and sk.skill_id == skip_skill_id:
                continue
            if sk.current_cooldown > 0:
                sk.current_cooldown = max(0, sk.current_cooldown - 1)

    @staticmethod
    def _reset_combat_skill_state(entity: Entity) -> None:
        """战斗结束时重置所有技能冷却、连携记录与快速道具额度"""
        for sk in entity.skills:
            sk.current_cooldown = 0
        entity.last_skill_id = None
        entity.combat_item_used_this_turn = False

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
        if all_dead and not current_node.event_resolved:
            evt.resolved = True
            current_node.active_event = evt
            current_node.event_resolved = True
            self._reset_combat_skill_state(player)
            if current_node.is_boss_node and player.is_alive:
                victory_now = True

        # 击败敌人发放远征金币（普通 +25 / 精英 +55 / 首领 +100）
        if newly_killed and player.is_player and player.is_alive:
            per_kill_gold = 100 if current_node.is_boss_node else (55 if is_elite else 25)
            player.gold += per_kill_gold * len(newly_killed)

        # 仅在玩家存活且非 Boss 通关时掉落异形战利品
        if newly_killed and player.is_player and player.is_alive and not victory_now:
            fortune_val = player.get_effective_attributes().fortune
            killed_names = "、".join(e.name for e in newly_killed)
            context_desc = f"{kill_context_prefix}击败了敌人「{killed_names}」"
            loot_items, loot_error = self._safe_generate_loot(
                world=world,
                fortune_value=fortune_val + (15 if is_elite else 0),
                count=2 * len(newly_killed),
                context=context_desc,
            )
            if loot_items:
                player.inventory.pending_loot.extend(loot_items)
                dropped_loot = [i.model_dump(mode="json") for i in loot_items]

        if all_dead and not victory_now and newly_killed and player.is_player and player.is_alive:
            self._maybe_grant_combat_skill_choices(
                player=player,
                world_meta=world.get("meta") or {},
                node_name=current_node.node_name,
                killed_names="、".join(e.name for e in newly_killed),
                is_elite=is_elite,
            )

        return newly_killed, dropped_loot, loot_error, learned_skill, pending_skill, victory_now

    def defend(self, player_id: str = "player_1") -> dict:
        """防守架势（杀戮尖塔核心战术动作）：本回合受击伤害减半、恢复 +8 MP、压力 -5，并执行敌人明牌意图"""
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
            if evt is None or evt.event_type != EventType.COMBAT or current_node.event_resolved:
                raise ValueError(f"当前位于【{current_node.node_name}】，没有进行中的战斗，无需防守架势")

            node_enemy_map = self._load_node_enemies(current_node)
            alive_before = [e for e in node_enemy_map.values() if e.is_alive]
            if not alive_before:
                raise ValueError("当前节点没有存活的敌人")

            healed_mp = min(player.max_mp - player.mp, 8)
            player.mp += healed_mp
            stress_before = player.stress
            player.stress = max(0, player.stress - 5)
            stress_delta = player.stress - stress_before

            newly_applied_player_statuses: set[str] = set()
            newly_applied_enemy_statuses: dict[str, set[str]] = {}
            enemy_turns = self._run_enemy_phase(
                alive_before,
                player,
                current_node.difficulty,
                damage_mult=0.5,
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

    def cast_skill(
        self,
        skill_ref: str,
        target_id: str | None = None,
        player_id: str = "player_1",
    ) -> dict:
        """释放角色已习得的动态技能（仅允许使用 player.skills 中的技能）"""
        with self._lock:
            world = self.store.get_world()
            if world is None:
                raise RuntimeError("世界尚未初始化")

            current_node = self.store.get_node(world["current_node_id"])
            player = self.store.get_entity(player_id)
            if current_node is None or player is None:
                raise ValueError("节点或玩家不存在")
            self._ensure_game_active(world, player)

            ref_clean = skill_ref.strip()
            skill = next(
                (
                    s
                    for s in player.skills
                    if s.skill_id == ref_clean or s.name == ref_clean
                ),
                None,
            )
            if skill is None:
                owned = "、".join(s.name for s in player.skills) or "无"
                raise ValueError(f"你尚未习得技能「{skill_ref}」（当前已习得：{owned}）")

            evt = current_node.active_event
            in_combat = (
                evt is not None
                and evt.event_type == EventType.COMBAT
                and not current_node.event_resolved
            )

            if in_combat and skill.current_cooldown > 0:
                raise ValueError(
                    f"【{skill.name}】冷却中（剩余 {skill.current_cooldown} 回合），请切换其他技能触发连携或使用普通行动"
                )

            is_echo_ready = bool(
                in_combat
                and skill.synergy_role == "echo"
                and player.last_skill_id
                and player.last_skill_id != skill.skill_id
            )
            mp_cost = max(2, int(skill.mp_cost) // 2) if is_echo_ready else int(skill.mp_cost)
            if player.mp < mp_cost:
                raise ValueError(
                    f"魔力不足！释放【{skill.name}】需要 {mp_cost} MP，当前仅剩 {player.mp} MP"
                )

            # 1. 自身技能（heal / buff）：战斗内外皆可用（战斗中严格遵守敏捷先攻顺序）
            if skill.target_type == "self":
                node_enemy_map = self._load_node_enemies(current_node) if in_combat else {}
                alive_before = [e for e in node_enemy_map.values() if e.is_alive]

                newly_applied_player_statuses: set[str] = set()
                newly_applied_enemy_statuses: dict[str, set[str]] = {}
                enemy_turns: list[dict[str, Any]] = []
                initiative_order: list[str] = []
                faster_enemies: list[Entity] = []
                slower_enemies: list[Entity] = []

                if in_combat and alive_before:
                    faster_enemies, slower_enemies, initiative_order = self._split_initiative(
                        player, alive_before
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

                attr_name = skill.attr_name
                healed_hp = 0
                cleansed_status: str | None = None
                applied_effect: dict[str, Any] | None = None
                synergy_triggered: dict[str, Any] | None = None
                roll_payload: dict[str, Any] | None = None
                spent_mp = 0
                player_acted = False

                if player.is_alive:
                    player_acted = True
                    spent_mp = mp_cost
                    player.mp = max(0, player.mp - spent_mp)

                    # 共鸣续航联动：上一回合用过其他技能 或 自身已有正面增益时触发【共鸣增幅】
                    has_pos_buff = any(
                        any(v > 0 for v in ef.modifier.values()) for ef in player.status_effects
                    )
                    if in_combat and skill.synergy_role == "sustain" and (
                        has_pos_buff or (player.last_skill_id and player.last_skill_id != skill.skill_id)
                    ):
                        mp_refund = min(player.max_mp - player.mp, 6)
                        player.mp += mp_refund
                        for ef in player.status_effects:
                            if any(v > 0 for v in ef.modifier.values()):
                                ef.duration = min(6, ef.duration + 1)
                        synergy_triggered = {
                            "role": "sustain",
                            "label": "共鸣增幅",
                            "mp_refund": mp_refund,
                            "detail": f"额外恢复 +{mp_refund} MP 并延长已有正面增益 1 回合",
                        }
                    stat_val = getattr(player.get_effective_attributes(), attr_name)
                    roll_res = self._roll_check(
                        stat_val,
                        extra_dice=player.extra_dice,
                        difficulty=current_node.difficulty if in_combat else 0,
                    )
                    outcome = roll_res["outcome"]
                    roll_payload = {
                        **roll_res,
                        "actor_name": f"{player.name}({skill.name})",
                        "attr_name": attr_name,
                        "outcome": outcome.value,
                    }

                    is_success = outcome in (
                        CheckOutcome.CRITICAL_SUCCESS,
                        CheckOutcome.SUCCESS,
                        CheckOutcome.HARD_SUCCESS,
                    )

                    if skill.effect_type == "heal" or skill.heal_amount > 0:
                        base_heal = max(10, skill.heal_amount) + stat_val // 5
                        if outcome == CheckOutcome.CRITICAL_SUCCESS:
                            healed_hp = min(player.max_hp - player.hp, int(base_heal * 1.5))
                        elif outcome in (CheckOutcome.SUCCESS, CheckOutcome.HARD_SUCCESS):
                            healed_hp = min(player.max_hp - player.hp, base_heal)
                        elif outcome == CheckOutcome.FAILURE:
                            healed_hp = min(player.max_hp - player.hp, base_heal // 2)
                        if healed_hp > 0:
                            player.hp += healed_hp
                        if is_success:
                            cleansed_status = self._cleanse_first_negative_status(player)

                    if is_success and skill.status_modifier:
                        st_name = skill.status_name or skill.name
                        dur = skill.status_duration + (
                            1 if outcome == CheckOutcome.CRITICAL_SUCCESS else 0
                        )
                        st = StatusEffect(
                            name=st_name,
                            modifier=dict(skill.status_modifier),
                            duration=dur,
                        )
                        self._apply_status_effect(player, st)
                        newly_applied_player_statuses.add(st_name)
                        applied_effect = {
                            "target_id": player.entity_id,
                            "target_name": player.name,
                            "name": st_name,
                            "modifier": st.modifier,
                            "duration": dur,
                        }

                newly_killed: list[Entity] = []
                dropped_loot: list[dict] = []
                loot_error: str | None = None
                learned_skill: dict | None = None
                pending_skill: dict | None = None
                victory_now = False

                if in_combat and alive_before and evt is not None:
                    if player.is_alive:
                        enemy_turns.extend(
                            self._run_enemy_phase(
                                slower_enemies,
                                player,
                                current_node.difficulty,
                                newly_applied_player_statuses=newly_applied_player_statuses,
                                newly_applied_enemy_statuses=newly_applied_enemy_statuses,
                            )
                        )
                    self._tick_status_effects(player, skip_names=newly_applied_player_statuses)
                    for en in node_enemy_map.values():
                        self._tick_status_effects(
                            en, skip_names=newly_applied_enemy_statuses.get(en.entity_id)
                        )
                    if player_acted:
                        skill.current_cooldown = skill.cooldown
                        player.last_skill_id = skill.skill_id
                    self._tick_skill_cooldowns(player, skip_skill_id=skill.skill_id if player_acted else None)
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
                        kill_context_prefix=f"玩家在【{current_node.node_name}】释放【{skill.name}】期间",
                    )

                updated_meta = self._build_updated_meta(world, player, victory_now)
                new_version = world["version"] + 1
                payload: dict[str, Any] = {
                    "action": "cast_skill",
                    "skill_id": skill.skill_id,
                    "skill_name": skill.name,
                    "attr_name": attr_name,
                    "mp_cost": spent_mp,
                    "initiative_order": initiative_order,
                    "player_acted": player_acted,
                    "healed_hp": healed_hp,
                    "cleansed_status": cleansed_status,
                    "applied_effect": applied_effect,
                    "synergy_triggered": synergy_triggered,
                    "enemy_turns": enemy_turns,
                    "dropped_loot": dropped_loot,
                    "loot_error": loot_error,
                    "learned_skill": learned_skill,
                    "pending_skill": pending_skill,
                    "player_hp": player.hp,
                    "player_mp": player.mp,
                    "player_is_alive": player.is_alive,
                    "combat_ended": bool(current_node.event_resolved) if in_combat else False,
                    "victory": victory_now,
                }
                if roll_payload is not None:
                    payload["roll_result"] = roll_payload

                events_to_append: list[tuple[int, str, dict[str, Any]]] = [
                    (new_version, "cast_skill", payload)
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
                    nodes=[current_node] if in_combat else [],
                    events=events_to_append,
                    meta=updated_meta,
                )
                return {"version": new_version, **payload}

            # 2. 敌方目标技能（damage / debuff_attack）：必须在战斗中
            if not in_combat or evt is None:
                raise ValueError(f"当前没有进行中的战斗，无法对敌人释放【{skill.name}】")

            node_enemy_map = self._load_node_enemies(current_node)
            alive_before = [e for e in node_enemy_map.values() if e.is_alive]
            if not alive_before:
                raise ValueError("当前节点没有存活的敌人")

            if target_id:
                defender = node_enemy_map.get(target_id) or next(
                    (e for e in node_enemy_map.values() if e.name == target_id),
                    None,
                )
                if defender is None:
                    raise ValueError(f"目标敌人「{target_id}」不在当前节点中")
            else:
                defender = alive_before[0]
            if not defender.is_alive:
                raise ValueError(f"{defender.name}已死亡，无法再次作为技能目标")

            return self._resolve_combat_exchange(
                world=world,
                current_node=current_node,
                evt=evt,
                attacker=player,
                defender=defender,
                node_enemy_map=node_enemy_map,
                attr_name=skill.attr_name,
                skill=skill,
                mp_cost=mp_cost,
            )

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

            # 计算技能联动增益（引爆终结 detonate / 连携追击 echo）
            synergy_dmg_mult = 1.0
            synergy_diff_bonus = 0
            if skill is not None:
                neg_effects = [
                    ef for ef in defender.status_effects if any(v < 0 for v in ef.modifier.values())
                ]
                if skill.synergy_role == "detonate" and len(neg_effects) >= 1:
                    synergy_dmg_mult = 1.5 + 0.2 * (len(neg_effects) - 1)
                    synergy_diff_bonus = -8
                    mp_refund = min(attacker.max_mp - attacker.mp, 4)
                    attacker.mp += mp_refund
                    synergy_triggered = {
                        "role": "detonate",
                        "label": f"连携引爆 ×{synergy_dmg_mult:.1f}",
                        "mp_refund": mp_refund,
                        "detail": f"引爆目标 {len(neg_effects)} 个减益印记，伤害×{synergy_dmg_mult:.1f}、难度-8、返还 {mp_refund} MP",
                    }
                elif (
                    skill.synergy_role == "echo"
                    and attacker.last_skill_id
                    and attacker.last_skill_id != skill.skill_id
                ):
                    synergy_dmg_mult = 1.35
                    # 刷新其他技能 1 回合冷却，让多技能轮转丝滑连招
                    for other_sk in attacker.skills:
                        if other_sk.skill_id != skill.skill_id and other_sk.current_cooldown > 0:
                            other_sk.current_cooldown = max(0, other_sk.current_cooldown - 1)
                    synergy_triggered = {
                        "role": "echo",
                        "label": "连携追击 ×1.35",
                        "mp_refund": 0,
                        "detail": "承接上回合技能：耗蓝减半、伤害+35%、其他技能冷却-1",
                    }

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
