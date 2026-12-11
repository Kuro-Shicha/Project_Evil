import random
from typing import Any

from app.core.models import Entity, MAX_PLAYER_SKILLS, Skill, VALID_ATTRS
from app.core.skill_generator import fallback_skill_for_attr, generate_skill_via_llm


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

        # 精选 3 个互补联动定位（优先补齐玩家尚未拥有的 detonate / echo / sustain / setup）
        owned_roles = {s.synergy_role for s in player.skills}
        role_attr_pool: dict[str, list[str]] = {
            "setup": ["strength", "fortune"],
            "detonate": ["intelligence"],
            "echo": ["dexterity"],
            "sustain": ["will", "tolerance"],
        }
        missing_roles = [r for r in ("detonate", "echo", "sustain", "setup") if r not in owned_roles]
        all_roles = missing_roles + [r for r in ("detonate", "echo", "sustain", "setup") if r in owned_roles]
        chosen_roles = all_roles[:3]

        existing = [s.name for s in player.skills] + [s.name for s in player.pending_skills]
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
