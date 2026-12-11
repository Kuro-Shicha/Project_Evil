import random
from typing import Any

from app.core.models import Entity, MAX_PLAYER_SKILLS, Skill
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
        return self._grant_top_attr_skill(
            player=player,
            context=f"玩家在【{node_name}】击败敌人「{killed_names}」后从实战中领悟的新技能",
            world_meta=world_meta,
        )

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
