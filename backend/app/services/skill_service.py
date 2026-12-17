import random
from typing import Any

from app.core.dice import CheckOutcome
from app.core.models import (
    Entity,
    EventType,
    MAX_PLAYER_SKILLS,
    Skill,
    StatusEffect,
    VALID_ATTRS,
)
from app.core.skill_generator import fallback_skill_for_attr, generate_skill_via_llm
from app.services.rules.combat_rules import apply_sustain_skill_synergy


class SkillMixin:
    """动态 LLM 技能生成、授予、领悟替换与放弃模块（上限 MAX_PLAYER_SKILLS）"""

    def generate_skill_safe(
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

    # 兼容内部旧调用名
    _safe_generate_skill = generate_skill_safe

    @staticmethod
    def _grant_skill_to_player(
        player: Entity, new_skill: Skill
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """
        向玩家授予新技能（上限 MAX_PLAYER_SKILLS = 4）：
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

    def _grant_top_attr_skill(
        self,
        player: Entity,
        context: str,
        world_meta: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """按玩家当前最高有效属性生成并授予 1 个不重名技能"""
        eff = player.get_effective_attributes().model_dump()
        top_attr = max(eff, key=lambda k: eff[k])
        existing = [s.name for s in player.skills] + [s.name for s in player.pending_skills]
        skill = self.generate_skill_safe(
            context=context,
            world_meta=world_meta,
            preferred_attr=top_attr,
            existing_names=existing,
        )
        return self._grant_skill_to_player(player, skill)

    def _build_combat_skill_choices(
        self,
        *,
        owned_roles: set[str],
        existing_names: list[str],
        world_meta: dict[str, Any],
        node_name: str,
        killed_names: str,
    ) -> list[Skill]:
        """无副作用地构建战斗胜利 3 选 1 技能候选池（1 个 LLM 动态技能 + 2 个互补兜底），可供后台预生成与并发结算复用"""
        role_attr_pool: dict[str, list[str]] = {
            "setup": ["strength", "fortune"],
            "detonate": ["intelligence"],
            "echo": ["dexterity"],
            "sustain": ["will", "tolerance"],
        }
        missing_roles = [r for r in ("detonate", "echo", "sustain", "setup") if r not in owned_roles]
        all_roles = missing_roles + [r for r in ("detonate", "echo", "sustain", "setup") if r in owned_roles]
        chosen_roles = all_roles[:3]

        existing = list(existing_names)
        choices: list[Skill] = []
        for idx, role in enumerate(chosen_roles):
            attr = random.choice(role_attr_pool[role])
            if idx == 0:
                sk = self.generate_skill_safe(
                    context=(
                        f"玩家在【{node_name}】击败敌人「{killed_names}」后领悟的联动技能"
                        f"（定位：{role}，请与已有技能形成起手/引爆/连携配合）"
                    ),
                    world_meta=world_meta,
                    preferred_attr=attr,
                    existing_names=existing,
                )
            else:
                sk = fallback_skill_for_attr(preferred_attr=attr, existing_names=set(existing))
            existing.append(sk.name)
            choices.append(sk)
        return choices

    @staticmethod
    def _dedupe_skill_choices(choices: list[Skill], existing_names: set[str]) -> list[Skill]:
        """发放预生成技能池前做一次去重兜底，避免与玩家战斗中刚习得的技能重名"""
        taken = set(existing_names)
        final_choices: list[Skill] = []
        for sk in choices:
            if sk.name in taken:
                sk = fallback_skill_for_attr(preferred_attr=sk.attr_name, existing_names=taken)
            taken.add(sk.name)
            final_choices.append(sk)
        return final_choices

    def _maybe_grant_combat_skill_choices(
        self,
        player: Entity,
        world_meta: dict[str, Any],
        node_name: str,
        killed_names: str,
        *,
        is_elite: bool = False,
    ) -> list[dict[str, Any]]:
        """战斗胜利后生成 3 选 1 技能候选池（精英战 100%，未满 2 技能 100%，普通战 55%）"""
        chance = 1.0 if (is_elite or len(player.skills) < 2) else 0.55
        if random.random() > chance:
            return []

        owned_roles = {s.synergy_role for s in player.skills}
        existing = [s.name for s in player.skills] + [s.name for s in player.pending_skills]
        choices = self._build_combat_skill_choices(
            owned_roles=owned_roles,
            existing_names=existing,
            world_meta=world_meta,
            node_name=node_name,
            killed_names=killed_names,
        )
        player.skill_reward_choices = choices
        return [s.model_dump(mode="json") for s in choices]

    def pick_skill_reward(
        self,
        skill_id: str | None = None,
        replace_skill_id: str | None = None,
        player_id: str = "player_1",
    ) -> dict:
        """从战斗后的 3 选 1 技能候选池中挑选 1 个习得（或传 skill_id=None 跳过换取补给与减压）"""
        with self._lock:
            world = self.store.get_world()
            player = self.store.get_entity(player_id)
            if world is None or player is None:
                raise ValueError("世界或玩家不存在")
            if not player.skill_reward_choices:
                raise ValueError("当前没有待选择的技能奖励")

            summary = ""
            if skill_id is None:
                before_sup = player.supplies
                player.supplies = min(player.max_supplies, player.supplies + 2)
                before_st = player.stress
                player.stress = max(0, player.stress - 10)
                player.skill_reward_choices = []
                summary = (
                    f"跳过技能奖励：补给 +{player.supplies - before_sup}，"
                    f"压力 {player.stress - before_st}"
                )
            else:
                chosen = next(
                    (s for s in player.skill_reward_choices if s.skill_id == skill_id), None
                )
                if chosen is None:
                    raise ValueError("技能候选池中不存在该技能")
                if len(player.skills) >= MAX_PLAYER_SKILLS:
                    if not replace_skill_id:
                        raise ValueError(
                            f"技能栏已满（最多 {MAX_PLAYER_SKILLS} 个技能），请指定要替换的旧技能"
                        )
                    idx = next(
                        (i for i, s in enumerate(player.skills) if s.skill_id == replace_skill_id),
                        None,
                    )
                    if idx is None:
                        raise ValueError("指定的待替换旧技能不存在")
                    old_name = player.skills[idx].name
                    player.skills[idx] = chosen
                    summary = f"习得「{chosen.name}」，替换了「{old_name}」"
                else:
                    player.skills.append(chosen)
                    summary = f"习得新技能「{chosen.name}」"
                player.skill_reward_choices = []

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
                        "skill_reward_picked",
                        {"skill_id": skill_id, "replace_skill_id": replace_skill_id, "summary": summary},
                    )
                ],
            )
            return {"summary": summary, "snapshot": self.get_snapshot()}

    @staticmethod
    def _upgrade_skill_in_place(player: Entity, skill_id: str) -> str:
        """在营火「磨砺战技」中强化 1 个已习得技能（增伤/增疗并降低 MP 消耗）"""
        target = next((s for s in player.skills if s.skill_id == skill_id), None)
        if target is None:
            raise ValueError("未找到要强化的技能")
        if target.name.endswith("+"):
            raise ValueError(f"【{target.name}】已经强化过，请选择其他技能")
        target.name = f"{target.name}+"
        target.mp_cost = max(4, target.mp_cost - 2)
        if target.target_type == "enemy":
            target.damage_bonus = min(14, target.damage_bonus + 4)
        elif target.effect_type == "heal" or target.heal_amount > 0:
            target.heal_amount = min(36, target.heal_amount + 8)
        if target.status_modifier:
            target.status_duration = min(5, target.status_duration + 1)
        return target.name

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
                    raise ValueError(
                        f"技能栏已满（最多 {MAX_PLAYER_SKILLS} 个技能），请指定要替换的旧技能"
                    )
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
                player.pending_skills = [
                    s for s in player.pending_skills if s.skill_id != skill_id
                ]

            new_version = world["version"] + 1
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
            )
            return self.get_snapshot()

    def cast_skill(
        self,
        skill_ref: str,
        target_id: str | None = None,
        player_id: str = "player_1",
    ) -> dict:
        """释放角色已习得的动态技能（仅允许使用 player.skills 中的技能）"""
        with self._lock:
            world, current_node, player = self._load_active_context(player_id)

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

                    synergy_triggered = apply_sustain_skill_synergy(
                        player, skill, in_combat=in_combat
                    )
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
                    self._tick_skill_cooldowns(
                        player, skip_skill_id=skill.skill_id if player_acted else None
                    )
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
