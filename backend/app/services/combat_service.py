import random
from typing import Any

from app.core.dice import CheckOutcome
from app.core.models import Entity, EventType, MAX_PLAYER_SKILLS, Skill, StatusEffect
from app.core.skill_generator import fallback_skill_for_attr, generate_skill_via_llm


COMBAT_ATTACK_ATTRS = ("strength", "dexterity", "intelligence")
SPELL_MP_COST = 10
ENEMY_SPELL_MP_COST = 10


class CombatMixin:
    """战斗回合裁决模块：多意图敌人 AI、六维属性全链路联动、动态 LLM 技能系统（上限 4 个）与 Boss 通关判定"""

    def _safe_generate_skill(
        self,
        context: str,
        world_meta: dict[str, Any] | None = None,
        preferred_attr: str = "strength",
        existing_names: list[str] | None = None,
    ) -> Skill:
        """优先调用 LLM 动态生成技能，失败或离线时自动降级到本地兜底模板"""
        taken = set(existing_names or [])
        if self.llm_provider is not None:
            try:
                llm = self.llm_provider()
                skill = generate_skill_via_llm(
                    llm=llm,
                    context=context,
                    world_meta=world_meta,
                    preferred_attr=preferred_attr,
                    existing_names=list(taken),
                )
                if skill.name not in taken:
                    return skill
            except Exception:
                pass
        return fallback_skill_for_attr(preferred_attr=preferred_attr, existing_names=taken)

    @staticmethod
    def _grant_skill_to_player(
        player: Entity, new_skill: Skill
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """
        向玩家授予新技能（严格守住上限 MAX_PLAYER_SKILLS = 4）：
        - 未满 4 个时直接习得，返回 (learned_skill, None)
        - 已满 4 个时放入 pending_skills 等待玩家选择替换或放弃，返回 (None, pending_skill)
        """
        if len(player.skills) < MAX_PLAYER_SKILLS:
            player.skills.append(new_skill)
            return new_skill.model_dump(mode="json"), None

        player.pending_skills.append(new_skill)
        if len(player.pending_skills) > 3:
            player.pending_skills = player.pending_skills[-3:]
        return None, new_skill.model_dump(mode="json")

    def _maybe_grant_combat_skill(
        self,
        player: Entity,
        world_meta: dict[str, Any],
        node_name: str,
        killed_names: str,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """战斗胜利后按概率由 LLM 领悟新技能（未满 2 个技能时必得 1 个，之后 50% 概率）"""
        chance = 1.0 if len(player.skills) < 2 else 0.5
        if random.random() > chance:
            return None, None
        eff = player.get_effective_attributes().model_dump()
        top_attr = max(eff, key=lambda k: eff[k])
        existing = [s.name for s in player.skills] + [s.name for s in player.pending_skills]
        skill = self._safe_generate_skill(
            context=f"玩家在【{node_name}】击败敌人「{killed_names}」后从实战中领悟的新技能",
            world_meta=world_meta,
            preferred_attr=top_attr,
            existing_names=existing,
        )
        return self._grant_skill_to_player(player, skill)

    def learn_pending_skill(
        self,
        skill_id: str,
        replace_skill_id: str | None = None,
        player_id: str = "player_1",
    ) -> dict:
        """从待领悟列表中习得新技能（已满 4 个时必须指定 replace_skill_id 替换旧技能）"""
        with self._lock:
            world = self.store.get_world()
            player = self.store.get_entity(player_id)
            if world is None or player is None:
                raise ValueError("世界或玩家不存在")

            pending = next((s for s in player.pending_skills if s.skill_id == skill_id), None)
            if pending is None:
                raise ValueError("待领悟技能列表中不存在该技能")

            replaced_name: str | None = None
            if len(player.skills) >= MAX_PLAYER_SKILLS:
                if not replace_skill_id:
                    raise ValueError(f"技能栏已满（最多 {MAX_PLAYER_SKILLS} 个技能），请指定要替换的旧技能")
                idx = next(
                    (i for i, s in enumerate(player.skills) if s.skill_id == replace_skill_id),
                    None,
                )
                if idx is None:
                    raise ValueError("指定的待替换旧技能不存在")
                replaced_name = player.skills[idx].name
                player.skills[idx] = pending
            else:
                player.skills.append(pending)

            player.pending_skills = [s for s in player.pending_skills if s.skill_id != skill_id]

            new_version = world["version"] + 1
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
                events=[
                    (
                        new_version,
                        "skill_learned",
                        {
                            "skill_id": pending.skill_id,
                            "skill_name": pending.name,
                            "replaced_skill_id": replace_skill_id,
                            "replaced_skill_name": replaced_name,
                        },
                    )
                ],
            )
            return self.get_snapshot()

    def discard_pending_skill(
        self, skill_id: str | None = None, player_id: str = "player_1"
    ) -> dict:
        """放弃单个或全部待领悟的新技能"""
        with self._lock:
            world = self.store.get_world()
            player = self.store.get_entity(player_id)
            if world is None or player is None:
                raise ValueError("世界或玩家不存在")

            if skill_id is None:
                player.pending_skills = []
            else:
                player.pending_skills = [s for s in player.pending_skills if s.skill_id != skill_id]

            new_version = world["version"] + 1
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
            )
            return self.get_snapshot()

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

    def _resolve_enemy_attack(
        self, enemy: Entity, player: Entity, difficulty: int
    ) -> dict[str, Any]:
        """单个存活敌人的多样化确定性行动回合（6 维属性全部生效）"""
        eff = enemy.get_effective_attributes()
        base = enemy.attributes
        player_eff = player.get_effective_attributes()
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
                applied_status = eff_obj.name
            elif outcome in (CheckOutcome.SUCCESS, CheckOutcome.HARD_SUCCESS):
                eff_obj = StatusEffect(name="震慑", modifier={"strength": -6}, duration=2)
                self._apply_status_effect(player, eff_obj)
                applied_status = eff_obj.name
            elif outcome == CheckOutcome.CRITICAL_FAILURE:
                self._apply_status_effect(
                    enemy, StatusEffect(name="士气溃散", modifier={"will": -8}, duration=2)
                )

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
                self._apply_status_effect(
                    enemy, StatusEffect(name="架势稳固", modifier={"tolerance": 10}, duration=2)
                )
                applied_status = "架势稳固"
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
            player.hp = max(0, player.hp - damage)
            if player.hp == 0:
                player.is_alive = False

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

    def _run_enemy_phase(
        self, enemies: list[Entity], player: Entity, difficulty: int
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
            turns.append(self._resolve_enemy_attack(enemy, player, difficulty))
        return turns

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

            mp_cost = int(skill.mp_cost)
            if player.mp < mp_cost:
                raise ValueError(
                    f"魔力不足！释放【{skill.name}】需要 {mp_cost} MP，当前仅剩 {player.mp} MP"
                )

            evt = current_node.active_event
            in_combat = (
                evt is not None
                and evt.event_type == EventType.COMBAT
                and not current_node.event_resolved
            )

            # 1. 自身技能（heal / buff）：战斗内外皆可用
            if skill.target_type == "self":
                node_enemy_map: dict[str, Entity] = {}
                alive_before: list[Entity] = []
                if in_combat:
                    for eid in current_node.enemy_ids:
                        ent = self.store.get_entity(eid)
                        if ent is not None:
                            node_enemy_map[eid] = ent
                    alive_before = [e for e in node_enemy_map.values() if e.is_alive]

                player.mp = max(0, player.mp - mp_cost)
                attr_name = skill.attr_name
                stat_val = getattr(player.get_effective_attributes(), attr_name)
                roll_res = self._roll_check(
                    stat_val,
                    extra_dice=player.extra_dice,
                    difficulty=current_node.difficulty if in_combat else 0,
                )
                outcome = roll_res["outcome"]

                healed_hp = 0
                cleansed_status: str | None = None
                applied_effect: dict[str, Any] | None = None
                newly_applied_player_statuses: set[str] = set()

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
                        neg_idx = next(
                            (
                                idx
                                for idx, ef in enumerate(player.status_effects)
                                if any(v < 0 for v in ef.modifier.values())
                            ),
                            None,
                        )
                        if neg_idx is not None:
                            cleansed_status = player.status_effects.pop(neg_idx).name

                if is_success and skill.status_modifier:
                    st_name = skill.status_name or skill.name
                    dur = skill.status_duration + (1 if outcome == CheckOutcome.CRITICAL_SUCCESS else 0)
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

                enemy_turns: list[dict[str, Any]] = []
                victory_now = False
                if in_combat and alive_before:
                    enemy_turns = self._run_enemy_phase(
                        alive_before, player, current_node.difficulty
                    )
                    self._tick_status_effects(player, skip_names=newly_applied_player_statuses)
                    for en in node_enemy_map.values():
                        self._tick_status_effects(en)
                    if all(not e.is_alive for e in node_enemy_map.values()):
                        assert evt is not None
                        evt.resolved = True
                        current_node.active_event = evt
                        current_node.event_resolved = True
                        if current_node.is_boss_node and player.is_alive:
                            victory_now = True

                updated_meta = dict(world.get("meta") or {})
                if not player.is_alive:
                    updated_meta["game_status"] = "defeat"
                elif victory_now:
                    updated_meta["game_status"] = "victory"

                new_version = world["version"] + 1
                payload: dict[str, Any] = {
                    "action": "cast_skill",
                    "skill_id": skill.skill_id,
                    "skill_name": skill.name,
                    "attr_name": attr_name,
                    "mp_cost": mp_cost,
                    "roll_result": {
                        **roll_res,
                        "actor_name": f"{player.name}({skill.name})",
                        "attr_name": attr_name,
                        "outcome": outcome.value,
                    },
                    "healed_hp": healed_hp,
                    "cleansed_status": cleansed_status,
                    "applied_effect": applied_effect,
                    "enemy_turns": enemy_turns,
                    "player_hp": player.hp,
                    "player_mp": player.mp,
                    "player_is_alive": player.is_alive,
                    "victory": victory_now,
                }
                events_to_append: list[tuple[int, str, dict[str, Any]]] = [
                    (new_version, "cast_skill", payload)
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
                    entities=[player, *node_enemy_map.values()],
                    nodes=[current_node] if in_combat else [],
                    events=events_to_append,
                    meta=updated_meta,
                )
                return {"version": new_version, **payload}

            # 2. 敌方目标技能（damage / debuff_attack）：必须在战斗中
            if not in_combat or evt is None:
                raise ValueError(f"当前没有进行中的战斗，无法对敌人释放【{skill.name}】")

            node_enemy_map = {}
            for eid in current_node.enemy_ids:
                ent = self.store.get_entity(eid)
                if ent is not None:
                    node_enemy_map[eid] = ent
            alive_before = [e for e in node_enemy_map.values() if e.is_alive]
            if not alive_before:
                raise ValueError("当前节点没有存活的敌人")

            defender = (
                node_enemy_map.get(target_id)
                if target_id and target_id in node_enemy_map
                else alive_before[0]
            )
            if defender is None or not defender.is_alive:
                raise ValueError("目标敌人不存在或已死亡")

            player_dex = player.get_effective_attributes().dexterity
            faster_enemies = [
                e for e in alive_before if e.get_effective_attributes().dexterity > player_dex
            ]
            slower_enemies = [
                e for e in alive_before if e.get_effective_attributes().dexterity <= player_dex
            ]
            initiative_order = (
                [
                    e.name
                    for e in sorted(
                        faster_enemies,
                        key=lambda x: x.get_effective_attributes().dexterity,
                        reverse=True,
                    )
                ]
                + [player.name]
                + [
                    e.name
                    for e in sorted(
                        slower_enemies,
                        key=lambda x: x.get_effective_attributes().dexterity,
                        reverse=True,
                    )
                ]
            )

            pre_enemy_turns = self._run_enemy_phase(faster_enemies, player, current_node.difficulty)

            serializable_roll: dict[str, Any] | None = None
            damage = 0
            backlash_damage = 0
            applied_debuff: dict[str, Any] | None = None
            newly_applied_enemy_statuses: dict[str, set[str]] = {}
            player_acted = False
            spent_mp = 0

            if player.is_alive and defender.is_alive:
                player_acted = True
                spent_mp = mp_cost
                player.mp = max(0, player.mp - spent_mp)
                attr_name = skill.attr_name
                atk_stat = getattr(player.get_effective_attributes(), attr_name)
                def_eff = defender.get_effective_attributes()
                evasion_mod = (
                    0
                    if skill.pierce_tolerance
                    else self._compute_evasion_modifier(player, defender)
                )
                eff_diff = max(0, current_node.difficulty + evasion_mod)
                skill_roll = self._roll_check(
                    atk_stat,
                    extra_dice=player.extra_dice,
                    difficulty=eff_diff,
                )
                outcome = skill_roll["outcome"]
                serializable_roll = {
                    **skill_roll,
                    "actor_name": f"{player.name}({skill.name})",
                    "attr_name": attr_name,
                    "outcome": outcome.value,
                }

                resist = def_eff.will // 5 if skill.pierce_tolerance else def_eff.tolerance // 4
                base_damage = max(8, atk_stat // 2 - resist + int(skill.damage_bonus))

                if outcome == CheckOutcome.CRITICAL_SUCCESS:
                    damage = base_damage + 10
                elif outcome == CheckOutcome.SUCCESS:
                    damage = base_damage
                elif outcome == CheckOutcome.HARD_SUCCESS:
                    damage = max(1, base_damage - 4)
                elif outcome == CheckOutcome.CRITICAL_FAILURE:
                    backlash_damage = 5
                    player.hp = max(0, player.hp - backlash_damage)
                    if player.hp == 0:
                        player.is_alive = False

                if damage > 0:
                    defender.hp = max(0, defender.hp - damage)
                    if defender.hp == 0:
                        defender.is_alive = False

                if (
                    outcome
                    in (
                        CheckOutcome.CRITICAL_SUCCESS,
                        CheckOutcome.SUCCESS,
                        CheckOutcome.HARD_SUCCESS,
                    )
                    and defender.is_alive
                    and skill.status_modifier
                ):
                    st_name = skill.status_name or skill.name
                    dur = skill.status_duration + (1 if outcome == CheckOutcome.CRITICAL_SUCCESS else 0)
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
                self._run_enemy_phase(slower_enemies, player, current_node.difficulty)
                if player.is_alive
                else []
            )
            enemy_turns = pre_enemy_turns + post_enemy_turns

            self._tick_status_effects(player)
            for en in node_enemy_map.values():
                self._tick_status_effects(
                    en, skip_names=newly_applied_enemy_statuses.get(en.entity_id)
                )

            newly_killed = [e for e in alive_before if not e.is_alive]
            dropped_loot: list[dict] = []
            loot_error: str | None = None
            learned_skill: dict | None = None
            pending_skill: dict | None = None

            if newly_killed and player.is_player:
                fortune_val = player.get_effective_attributes().fortune
                killed_names = "、".join(e.name for e in newly_killed)
                context_desc = f"玩家在【{current_node.node_name}】用【{skill.name}】击败了敌人「{killed_names}」"
                loot_items, loot_error = self._safe_generate_loot(
                    world=world,
                    fortune_value=fortune_val,
                    count=2 * len(newly_killed),
                    context=context_desc,
                )
                if loot_items:
                    player.inventory.pending_loot.extend(loot_items)
                    dropped_loot = [i.model_dump(mode="json") for i in loot_items]

            all_dead = all(not e.is_alive for e in node_enemy_map.values())
            victory_now = False
            if all_dead and not current_node.event_resolved:
                evt.resolved = True
                current_node.active_event = evt
                current_node.event_resolved = True
                if current_node.is_boss_node and player.is_alive:
                    victory_now = True
                elif newly_killed and player.is_alive:
                    learned_skill, pending_skill = self._maybe_grant_combat_skill(
                        player=player,
                        world_meta=world.get("meta") or {},
                        node_name=current_node.node_name,
                        killed_names="、".join(e.name for e in newly_killed),
                    )

            updated_meta = dict(world.get("meta") or {})
            if not player.is_alive:
                updated_meta["game_status"] = "defeat"
            elif victory_now:
                updated_meta["game_status"] = "victory"

            new_version = world["version"] + 1
            event_payload: dict[str, Any] = {
                "action": "cast_skill",
                "skill_id": skill.skill_id,
                "skill_name": skill.name,
                "attacker_id": player.entity_id,
                "defender_id": defender.entity_id,
                "defender_name": defender.name,
                "attr_name": skill.attr_name,
                "mp_cost": spent_mp,
                "initiative_order": initiative_order,
                "player_acted": player_acted,
                "damage": damage,
                "backlash_damage": backlash_damage,
                "applied_effect": applied_debuff,
                "enemy_turns": enemy_turns,
                "dropped_loot": dropped_loot,
                "loot_error": loot_error,
                "learned_skill": learned_skill,
                "pending_skill": pending_skill,
                "attacker_hp": player.hp,
                "attacker_mp": player.mp,
                "attacker_is_alive": player.is_alive,
                "defender_hp": defender.hp,
                "defender_is_alive": defender.is_alive,
                "combat_ended": current_node.event_resolved,
                "victory": victory_now,
            }
            if serializable_roll is not None:
                event_payload["attack_result"] = serializable_roll

            events_to_append = [(new_version, "cast_skill", event_payload)]
            for dead_enemy in newly_killed:
                new_version += 1
                events_to_append.append(
                    (
                        new_version,
                        "entity_died",
                        {"entity_id": dead_enemy.entity_id, "killed_by": player.entity_id},
                    )
                )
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
                entities=[player, *node_enemy_map.values()],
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

        if attr_name == "intelligence" and attacker.mp < SPELL_MP_COST:
            raise ValueError(
                f"魔力不足（施放智力/法术攻击需要 {SPELL_MP_COST} MP，当前仅剩 {attacker.mp} MP）"
            )

        evt = current_node.active_event
        if evt is None or evt.event_type != EventType.COMBAT or current_node.event_resolved:
            raise ValueError(f"当前位于【{current_node.node_name}】，当前没有进行中的战斗事件")
        if defender_id not in current_node.enemy_ids:
            raise ValueError(f"目标敌人不在当前节点【{current_node.node_name}】中，无法攻击")

        node_enemy_map: dict[str, Entity] = {}
        for eid in current_node.enemy_ids:
            ent = self.store.get_entity(eid)
            if ent is not None:
                node_enemy_map[eid] = ent

        defender = node_enemy_map.get(defender_id)
        if defender is None:
            raise ValueError("目标敌人不存在")

        if not attacker.is_alive:
            raise ValueError(f"{attacker.name}已死亡，无法攻击")
        if not defender.is_alive:
            raise ValueError(f"{defender.name}已死亡，无法再次攻击")

        alive_before = [e for e in node_enemy_map.values() if e.is_alive]
        player_dex = attacker.get_effective_attributes().dexterity

        faster_enemies = [
            e for e in alive_before if e.get_effective_attributes().dexterity > player_dex
        ]
        slower_enemies = [
            e for e in alive_before if e.get_effective_attributes().dexterity <= player_dex
        ]
        initiative_order = (
            [
                e.name
                for e in sorted(
                    faster_enemies,
                    key=lambda x: x.get_effective_attributes().dexterity,
                    reverse=True,
                )
            ]
            + [attacker.name]
            + [
                e.name
                for e in sorted(
                    slower_enemies,
                    key=lambda x: x.get_effective_attributes().dexterity,
                    reverse=True,
                )
            ]
        )

        pre_enemy_turns = self._run_enemy_phase(faster_enemies, attacker, current_node.difficulty)

        serializable_roll: dict[str, Any] | None = None
        damage = 0
        backlash_damage = 0
        mp_cost = 0
        player_acted = False
        if attacker.is_alive and defender.is_alive:
            player_acted = True
            if attr_name == "intelligence":
                mp_cost = SPELL_MP_COST
                attacker.mp = max(0, attacker.mp - mp_cost)
            atk_stat = getattr(attacker.get_effective_attributes(), attr_name)
            def_eff = defender.get_effective_attributes()
            evasion_mod = (
                0
                if attr_name == "intelligence"
                else self._compute_evasion_modifier(attacker, defender)
            )
            eff_diff = max(0, current_node.difficulty + evasion_mod)
            attack_result = self._roll_check(
                atk_stat,
                extra_dice=attacker.extra_dice,
                difficulty=eff_diff,
            )
            outcome = attack_result["outcome"]
            serializable_roll = {
                **attack_result,
                "actor_name": attacker.name,
                "attr_name": attr_name,
                "outcome": outcome.value,
            }

            if attr_name == "intelligence":
                base_damage = max(10, atk_stat // 2 - def_eff.will // 5 + 4)
            else:
                base_damage = max(8, atk_stat // 2 - def_eff.tolerance // 4)

            if outcome == CheckOutcome.CRITICAL_SUCCESS:
                damage = base_damage + 10
            elif outcome == CheckOutcome.SUCCESS:
                damage = base_damage
            elif outcome == CheckOutcome.HARD_SUCCESS:
                damage = max(1, base_damage - 5)
            elif outcome == CheckOutcome.CRITICAL_FAILURE:
                backlash_damage = 5
                attacker.hp = max(0, attacker.hp - backlash_damage)
                if attacker.hp == 0:
                    attacker.is_alive = False

            if damage > 0:
                defender.hp = max(0, defender.hp - damage)
                if defender.hp == 0:
                    defender.is_alive = False

        post_enemy_turns = (
            self._run_enemy_phase(slower_enemies, attacker, current_node.difficulty)
            if attacker.is_alive
            else []
        )
        enemy_turns = pre_enemy_turns + post_enemy_turns

        self._tick_status_effects(attacker)
        for en in node_enemy_map.values():
            self._tick_status_effects(en)

        newly_killed = [e for e in alive_before if not e.is_alive]
        dropped_loot: list[dict] = []
        loot_error: str | None = None
        learned_skill: dict | None = None
        pending_skill: dict | None = None

        if newly_killed and attacker.is_player:
            fortune_val = attacker.get_effective_attributes().fortune
            killed_names = "、".join(e.name for e in newly_killed)
            context_desc = f"玩家在【{current_node.node_name}】击败了敌人「{killed_names}」"
            loot_items, loot_error = self._safe_generate_loot(
                world=world,
                fortune_value=fortune_val,
                count=2 * len(newly_killed),
                context=context_desc,
            )
            if loot_items:
                attacker.inventory.pending_loot.extend(loot_items)
                dropped_loot = [i.model_dump(mode="json") for i in loot_items]

        all_dead = all(not e.is_alive for e in node_enemy_map.values())
        victory_now = False
        if all_dead and not current_node.event_resolved:
            evt.resolved = True
            current_node.active_event = evt
            current_node.event_resolved = True
            if current_node.is_boss_node and attacker.is_alive:
                victory_now = True
            elif newly_killed and attacker.is_player and attacker.is_alive:
                learned_skill, pending_skill = self._maybe_grant_combat_skill(
                    player=attacker,
                    world_meta=world.get("meta") or {},
                    node_name=current_node.node_name,
                    killed_names="、".join(e.name for e in newly_killed),
                )

        updated_meta = dict(world.get("meta") or {})
        if not attacker.is_alive:
            updated_meta["game_status"] = "defeat"
        elif victory_now:
            updated_meta["game_status"] = "victory"

        new_version = world["version"] + 1
        event_payload: dict[str, Any] = {
            "attacker_id": attacker.entity_id,
            "defender_id": defender.entity_id,
            "defender_name": defender.name,
            "attr_name": attr_name,
            "mp_cost": mp_cost,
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
        if serializable_roll is not None:
            event_payload["attack_result"] = serializable_roll

        events_to_append: list[tuple[int, str, dict[str, Any]]] = [
            (new_version, "attack", event_payload)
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
        if victory_now:
            new_version += 1
            events_to_append.append(
                (
                    new_version,
                    "game_victory",
                    {
                        "player_id": attacker.entity_id,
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
            entities=[attacker, *node_enemy_map.values()],
            nodes=[current_node],
            events=events_to_append,
            meta=updated_meta,
        )
        return {"version": new_version, **event_payload}
