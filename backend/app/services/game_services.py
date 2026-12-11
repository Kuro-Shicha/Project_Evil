from collections import deque
from collections.abc import Callable
import threading
from typing import Any

from app.core.default_lorebooks import seed_default_lorebooks
from app.core.dice import roll_check
from app.core.map_generator import generate_layered_map_skeleton
from app.core.models import (
    Attributes,
    DEFAULT_ALLOCATION,
    Entity,
    EventType,
    InventoryGrid,
    MapGenConfig,
    MapNode,
    Skill,
    StatusEffect,
    calculate_derived_vitals,
)
from app.core.world_loader import load_world_template
from app.database.store import GameStore
from app.services.combat_service import (
    SPELL_MP_COST,
    CombatMixin,
)
from app.services.event_service import EventMixin
from app.services.inventory_service import InventoryMixin
from app.services.skill_service import SkillMixin

__all__ = [
    "GameService",
    "SPELL_MP_COST",
]


class GameService(SkillMixin, CombatMixin, EventMixin, InventoryMixin):
    """游戏核心规则门面：组合技能、战斗、事件与背包模块，统一提供原子提交与并发保护"""

    def __init__(self, store: GameStore, llm_provider: Callable[[], Any] | None = None):
        self.store = store
        self.llm_provider = llm_provider
        self._lock = threading.RLock()

    @staticmethod
    def _roll_check(*args: Any, **kwargs: Any) -> dict:
        return roll_check(*args, **kwargs)

    def _load_node_enemies(self, node: MapNode) -> dict[str, Entity]:
        """加载指定节点上所有存在的敌人实体映射"""
        enemy_map: dict[str, Entity] = {}
        for eid in node.enemy_ids:
            ent = self.store.get_entity(eid)
            if ent is not None:
                enemy_map[eid] = ent
        return enemy_map

    @staticmethod
    def _cleanse_first_negative_status(entity: Entity) -> str | None:
        """驱散实体身上的第一个负面状态并返回其名称"""
        neg_idx = next(
            (
                idx
                for idx, ef in enumerate(entity.status_effects)
                if any(v < 0 for v in ef.modifier.values())
            ),
            None,
        )
        if neg_idx is not None:
            return entity.status_effects.pop(neg_idx).name
        return None

    @staticmethod
    def _build_updated_meta(
        world: dict[str, Any], player: Entity, victory_now: bool
    ) -> dict[str, Any]:
        """根据玩家生死与通关判定生成更新后的 world.meta"""
        updated_meta = dict(world.get("meta") or {})
        if not player.is_alive:
            updated_meta["game_status"] = "defeat"
        elif victory_now:
            updated_meta["game_status"] = "victory"
        return updated_meta

    @staticmethod
    def _append_victory_event(
        events_to_append: list[tuple[int, str, dict[str, Any]]],
        version: int,
        victory_now: bool,
        player: Entity,
        current_node: MapNode,
        updated_meta: dict[str, Any],
    ) -> int:
        """若本回合达成通关，则递增版本号并追加 game_victory 事件"""
        if victory_now:
            version += 1
            events_to_append.append(
                (
                    version,
                    "game_victory",
                    {
                        "player_id": player.entity_id,
                        "boss_node_id": current_node.node_id,
                        "goal": updated_meta.get("goal", ""),
                    },
                )
            )
        return version

    @staticmethod
    def _determine_risk_level(event_type: EventType, difficulty: int) -> str:
        """由规则引擎根据事件类型与节点难度确定性裁定风险等级，不信任 LLM 传入的低风险参数"""
        if event_type == EventType.REST:
            return "low"
        if event_type == EventType.COMBAT:
            return "high" if difficulty >= 10 else "medium"
        if difficulty >= 10:
            return "high"
        if difficulty >= 5:
            return "medium"
        return "low"

    @staticmethod
    def _ensure_game_active(world: dict[str, Any], player: Entity) -> None:
        status = (world.get("meta") or {}).get("game_status", "playing")
        if status == "victory":
            raise ValueError("本局已经通关胜利！可以查看结算战绩或开启新局")
        if not player.is_alive or status == "defeat":
            raise ValueError(f"{player.name}已死亡，无法继续行动")

    @staticmethod
    def _tick_status_effects(entity: Entity, skip_names: set[str] | None = None) -> None:
        """回合结束时递减临时状态持续回合数，归零自动清除（duration == -1 表示永久）"""
        skip = skip_names or set()
        remaining: list[StatusEffect] = []
        for ef in entity.status_effects:
            if ef.duration < 0 or ef.name in skip:
                remaining.append(ef)
                continue
            next_dur = ef.duration - 1
            if next_dur > 0:
                remaining.append(ef.model_copy(update={"duration": next_dur}))
        entity.status_effects = remaining

    @staticmethod
    def _apply_status_effect(entity: Entity, effect: StatusEffect, max_effects: int = 4) -> None:
        """施加或刷新同名状态效果（防止无限叠加），并限制同时生效数量"""
        filtered = [ef for ef in entity.status_effects if ef.name != effect.name]
        filtered.append(effect)
        if len(filtered) > max_effects:
            permanent = [ef for ef in filtered if ef.duration < 0]
            temp = [ef for ef in filtered if ef.duration >= 0]
            keep_temp = max(1, max_effects - len(permanent))
            filtered = permanent + temp[-keep_temp:]
        entity.status_effects = filtered

    @staticmethod
    def _build_map_from_template(
        template_nodes: list[MapNode],
        preset_enemies: list[Entity],
        start_node_id: str,
    ) -> tuple[list[MapNode], list[Entity], str]:
        """根据剧本 JSON 中的 nodes、start_node_id 和 enemies 构建真实地图与敌人池"""
        cloned_nodes = [n.model_copy(deep=True) for n in template_nodes]
        cloned_enemies = [e.model_copy(deep=True) for e in preset_enemies]
        node_map = {n.node_id: n for n in cloned_nodes}

        has_explicit_layers = any(n.layer > 0 for n in cloned_nodes)
        if not has_explicit_layers and start_node_id in node_map:
            depths: dict[str, int] = {start_node_id: 0}
            queue: deque[str] = deque([start_node_id])
            while queue:
                cur_id = queue.popleft()
                cur_depth = depths[cur_id]
                for nb_id in node_map[cur_id].neighbor_nodes:
                    if nb_id in node_map and nb_id not in depths:
                        depths[nb_id] = cur_depth + 1
                        queue.append(nb_id)
            for node in cloned_nodes:
                node.layer = depths.get(node.node_id, 0)

        for node in cloned_nodes:
            node.visited = node.node_id == start_node_id
            node.event_resolved = False
            node.active_event = None
            node.content_generated = bool(node.node_name.strip() and node.description.strip())

        if not any(n.is_boss_node for n in cloned_nodes):
            boss_node: MapNode | None = None
            if cloned_enemies:
                boss_enemy = max(cloned_enemies, key=lambda e: e.max_hp)
                boss_node = next(
                    (n for n in cloned_nodes if boss_enemy.entity_id in n.enemy_ids),
                    None,
                )
            if boss_node is None and cloned_nodes:
                boss_node = max(cloned_nodes, key=lambda n: (n.layer, n.difficulty))
            if boss_node is not None:
                boss_node.is_boss_node = True

        return cloned_nodes, cloned_enemies, start_node_id

    def init_world(
        self,
        world_id: str = "dark_forest",
        player_name: str = "无名旅者",
        allocation: dict[str, int] | None = None,
        use_random_map: bool | None = None,
        map_config: MapGenConfig | dict[str, Any] | None = None,
        starter_skill: dict[str, Any] | Skill | None = None,
        player_bio: str = "",
    ) -> dict:
        """从世界观配置初始化全新一局游戏（支持玩家自定义地图层数、每层节点数、节点权重与敌人强度）"""
        with self._lock:
            tpl = load_world_template(world_id)
            alloc = allocation or dict(DEFAULT_ALLOCATION)
            attrs = Attributes.from_player_allocation(**alloc)
            max_hp, max_mp = calculate_derived_vitals(attrs)

            if isinstance(map_config, MapGenConfig):
                effective_map_cfg = map_config
            elif isinstance(map_config, dict):
                effective_map_cfg = MapGenConfig.model_validate(map_config)
            else:
                effective_map_cfg = tpl.map_config

            world_meta = {
                "world_id": tpl.world_id,
                "title": tpl.title,
                "genre": tpl.genre,
                "background_prompt": tpl.background_prompt,
                "goal": tpl.goal,
                "map_config": effective_map_cfg.model_dump(mode="json"),
                "game_status": "playing",
            }

            if isinstance(starter_skill, Skill):
                initial_skill = starter_skill.model_copy(deep=True)
            elif isinstance(starter_skill, dict):
                initial_skill = Skill.model_validate(starter_skill)
            else:
                attr_dict = attrs.model_dump()
                top_attr = max(attr_dict, key=lambda k: attr_dict[k])
                initial_skill = self._safe_generate_skill(
                    context=f"角色「{player_name.strip() or '无名旅者'}」的初始招牌技能。简介：{player_bio or '初出茅庐的冒险者'}",
                    world_meta=world_meta,
                    preferred_attr=top_attr,
                )

            player = Entity(
                entity_id="player_1",
                name=player_name.strip() or "无名旅者",
                is_player=True,
                attributes=attrs,
                hp=max_hp,
                max_hp=max_hp,
                mp=max_mp,
                max_mp=max_mp,
                extra_dice=[],
                status_effects=[],
                skills=[initial_skill],
                pending_skills=[],
                inventory=InventoryGrid(cols=6, rows=5, items=[], pending_loot=[]),
            )

            should_generate_random = (
                use_random_map is True
                or map_config is not None
                or not tpl.nodes
            )
            if should_generate_random:
                map_nodes, cloned_enemies, start_node_id = generate_layered_map_skeleton(
                    preset_enemies=tpl.enemies,
                    map_config=effective_map_cfg,
                )
            else:
                map_nodes, cloned_enemies, start_node_id = self._build_map_from_template(
                    template_nodes=tpl.nodes,
                    preset_enemies=tpl.enemies,
                    start_node_id=tpl.start_node_id or tpl.nodes[0].node_id,
                )

            self.store.reset()
            seed_default_lorebooks(self.store, tpl.world_id)

            all_entities_map: dict[str, Entity] = {
                player.entity_id: player,
                **{e.entity_id: e for e in cloned_enemies},
            }
            start_node = next((n for n in map_nodes if n.node_id == start_node_id), None)
            spawned_entities: list[Entity] = []
            if start_node is not None:
                _, spawned_entities = self._prepare_node_event(
                    start_node,
                    all_entities=all_entities_map,
                    genre=tpl.genre,
                    world_meta=world_meta,
                    prev_node_name=None,
                )

            self.store.commit_turn(
                version=0,
                action_count=0,
                current_node_id=start_node_id,
                entities=[player, *cloned_enemies, *spawned_entities],
                nodes=map_nodes,
                meta=world_meta,
            )
            return self.get_snapshot()

    def init_demo_world(self) -> dict:
        return self.init_world(world_id="dark_forest")

    def get_snapshot(self) -> dict:
        """从数据库读取最新权威状态（F5 刷新恢复）"""
        world = self.store.get_world()
        if world is None:
            raise RuntimeError("世界尚未初始化，请先调用 init_demo_world()")

        current_node = self.store.get_node(world["current_node_id"])
        all_nodes = {n.node_id: n for n in self.store.list_nodes()}
        all_entities = {e.entity_id: e for e in self.store.list_entities()}

        def _serialize_entity(ent: Entity) -> dict:
            data = ent.model_dump(mode="json")
            data["effective_attributes"] = ent.get_effective_attributes().model_dump()
            return data

        neighbor_info = []
        node_enemies = []
        move_lock_reason = None
        if current_node:
            move_lock_reason = self._get_move_lock_reason(current_node, all_entities)
            for nid in current_node.neighbor_nodes:
                if nid in all_nodes:
                    neighbor_info.append(
                        {
                            "node_id": nid,
                            "node_name": all_nodes[nid].node_name,
                            "node_type": all_nodes[nid].node_type.value,
                            "risk_level": all_nodes[nid].risk_level,
                            "reward_hint": all_nodes[nid].reward_hint,
                            "supply_cost": all_nodes[nid].supply_cost,
                            "special_tag": all_nodes[nid].special_tag,
                            "visited": all_nodes[nid].visited,
                            "is_boss_node": all_nodes[nid].is_boss_node,
                            "is_locked": all_nodes[nid].is_locked,
                            "required_key": all_nodes[nid].required_key,
                        }
                    )
            for eid in current_node.enemy_ids:
                if eid in all_entities:
                    node_enemies.append(_serialize_entity(all_entities[eid]))

        node_npcs = [
            npc.model_dump(mode="json") for npc in (current_node.npcs if current_node else [])
        ]

        all_nodes_summary = [
            {
                "node_id": n.node_id,
                "node_name": n.node_name,
                "node_type": n.node_type.value,
                "difficulty": n.difficulty,
                "risk_level": n.risk_level,
                "reward_hint": n.reward_hint,
                "supply_cost": n.supply_cost,
                "special_tag": n.special_tag,
                "neighbor_nodes": n.neighbor_nodes,
                "visited": n.visited,
                "event_resolved": n.event_resolved,
                "active_event_type": n.active_event.event_type.value if n.active_event else None,
                "layer": n.layer,
                "is_boss_node": n.is_boss_node,
                "content_generated": n.content_generated,
                "is_locked": n.is_locked,
                "required_key": n.required_key,
            }
            for n in all_nodes.values()
        ]

        world_meta = world.get("meta") or {}
        player_ent = all_entities.get("player_1")
        game_status = world_meta.get("game_status", "playing")
        if player_ent is not None and not player_ent.is_alive:
            game_status = "defeat"

        return {
            "world": {
                "version": world["version"],
                "action_count": world["action_count"],
                "current_node_id": world["current_node_id"],
            },
            "world_meta": world_meta,
            "game_status": game_status,
            "current_node": current_node.model_dump(mode="json") if current_node else None,
            "can_move": move_lock_reason is None and game_status == "playing",
            "move_lock_reason": move_lock_reason,
            "neighbors": neighbor_info,
            "all_nodes": all_nodes_summary,
            "node_enemies": node_enemies,
            "node_npcs": node_npcs,
            "player": _serialize_entity(player_ent) if player_ent else None,
        }

    def move_to(self, target_node_id: str, player_id: str = "player_1") -> dict:
        with self._lock:
            world = self.store.get_world()
            if world is None:
                raise RuntimeError("世界尚未初始化")

            current_node = self.store.get_node(world["current_node_id"])
            target_node = self.store.get_node(target_node_id)
            player = self.store.get_entity(player_id)

            if current_node is None or target_node is None or player is None:
                raise ValueError("节点或玩家不存在")
            self._ensure_game_active(world, player)

            all_entities = {e.entity_id: e for e in self.store.list_entities()}
            lock_reason = self._get_move_lock_reason(current_node, all_entities)
            if lock_reason is not None:
                raise ValueError(lock_reason)

            if target_node_id not in current_node.neighbor_nodes:
                raise ValueError(f"无法从【{current_node.node_name}】直接前往【{target_node.node_name}】")
            if target_node.is_locked:
                key_hint = target_node.required_key or "对应钥匙"
                raise ValueError(f"【{target_node.node_name}】已上锁，背包中没有使用钥匙「{key_hint}」解锁前无法进入")

            effects_before = [ef.model_dump() for ef in player.status_effects]
            self._tick_status_effects(player)
            effects_changed = [ef.model_dump() for ef in player.status_effects] != effects_before

            is_first_visit = not target_node.visited
            target_node.visited = True
            new_action_count = world["action_count"] + (1 if is_first_visit else 0)
            expected_version = world["version"]
            move_version = expected_version + 1

            # 远征补给与压力消耗（可见、可规划的路线代价，不再只靠突发扣血）
            travel_cost = target_node.supply_cost if is_first_visit else (1 if target_node.supply_cost > 0 else 0)
            supplies_before = player.supplies
            stress_before = player.stress
            hp_before = player.hp
            starvation_attrition = False

            if travel_cost > 0:
                if player.supplies >= travel_cost:
                    player.supplies -= travel_cost
                else:
                    # 按缺口比例施加饥饿消耗，避免持有部分补给时仍承受全额惩罚
                    shortfall_ratio = (travel_cost - player.supplies) / travel_cost
                    player.supplies = 0
                    starvation_attrition = True
                    stress_gain = max(4, int(round(12 * shortfall_ratio)))
                    hp_loss = max(2, int(round(6 * shortfall_ratio)))
                    player.stress = min(player.max_stress, player.stress + stress_gain)
                    if player.hp > 1:
                        player.hp = max(1, player.hp - hp_loss)

            if is_first_visit:
                if target_node.is_boss_node or target_node.risk_level == "boss":
                    player.stress = min(player.max_stress, player.stress + 10)
                elif target_node.risk_level == "elite" or target_node.special_tag == "elite":
                    player.stress = min(player.max_stress, player.stress + 6)

            player_resources_changed = (
                player.supplies != supplies_before
                or player.stress != stress_before
                or player.hp != hp_before
            )

            world_meta = world.get("meta") or {}
            genre = world_meta.get("genre", "暗黑奇幻")
            triggered_event, spawned_entities = self._prepare_node_event(
                target_node,
                all_entities=all_entities,
                genre=genre,
                world_meta=world_meta,
                prev_node_name=current_node.node_name,
            )

            events_to_append: list[tuple[int, str, dict[str, Any]]] = [
                (
                    move_version,
                    "move",
                    {
                        "from": current_node.node_id,
                        "to": target_node.node_id,
                        "to_type": target_node.node_type.value,
                        "is_first_visit": is_first_visit,
                        "action_count": new_action_count,
                        "supply_spent": supplies_before - player.supplies,
                        "stress_delta": player.stress - stress_before,
                        "starvation_attrition": starvation_attrition,
                        "triggered_event": (
                            triggered_event.model_dump(mode="json") if triggered_event else None
                        ),
                    },
                )
            ]

            new_version = move_version
            entities_to_save: list[Entity] = list(spawned_entities)
            if effects_changed or player_resources_changed:
                entities_to_save.append(player)

            bonus_dice_event = self._maybe_roll_bonus_dice(
                player=player,
                new_action_count=new_action_count,
                difficulty=target_node.difficulty,
                did_increment=is_first_visit,
            )
            if bonus_dice_event is not None:
                new_version += 1
                if player not in entities_to_save:
                    entities_to_save.append(player)
                events_to_append.append((new_version, "fortune_dice_reward", bonus_dice_event))

            self.store.commit_turn(
                version=new_version,
                action_count=new_action_count,
                current_node_id=target_node.node_id,
                expected_version=expected_version,
                entities=entities_to_save,
                nodes=[target_node],
                events=events_to_append,
            )

            return {
                "version": new_version,
                "action_count": new_action_count,
                "current_node": target_node.model_dump(mode="json"),
                "triggered_event": triggered_event.model_dump(mode="json") if triggered_event else None,
                "bonus_dice_event": bonus_dice_event,
            }
