from collections import deque
from collections.abc import Callable
import threading
from typing import Any
import uuid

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
from app.core.scenario_models import ScenarioConfig
from app.core.world_loader import compute_template_digest, load_world_template
from app.database.store import ConcurrencyError, GameStore
from app.services.check_service import CheckNpcMixin
from app.services.combat_service import (
    SPELL_MP_COST,
    CombatMixin,
)
from app.services.event_service import EventMixin
from app.services.inventory_service import InventoryMixin
from app.services.rules.entity_rules import (
    append_victory_event as _rule_append_victory_event,
    apply_status_effect as _rule_apply_status_effect,
    build_updated_meta as _rule_build_updated_meta,
    cleanse_first_negative_status as _rule_cleanse_first_negative_status,
    determine_risk_level as _rule_determine_risk_level,
    ensure_game_active as _rule_ensure_game_active,
    get_move_lock_reason as _rule_get_move_lock_reason,
    tick_status_effects as _rule_tick_status_effects,
)
from app.services.scenario_service import (
    apply_scenario_choice,
    build_public_scenario_state,
    init_scenario_runtime,
    should_defer_boss_combat,
    sync_scenario_for_node,
    validate_scenario_on_map,
)
from app.services.skill_service import SkillMixin
from app.services.town_shop_service import TownShopMixin

__all__ = [
    "GameService",
    "SPELL_MP_COST",
]


class GameService(SkillMixin, CombatMixin, TownShopMixin, CheckNpcMixin, EventMixin, InventoryMixin):
    """游戏核心规则门面：组合技能、战斗、营地/行商、检定/NPC、事件与背包模块，统一提供原子提交与并发保护"""

    def __init__(self, store: GameStore, llm_provider: Callable[[], Any] | None = None):
        self.store = store
        self.llm_provider = llm_provider
        self._lock = threading.RLock()

    @staticmethod
    def _roll_check(*args: Any, **kwargs: Any) -> dict:
        return roll_check(*args, **kwargs)

    def _load_active_context(
        self, player_id: str = "player_1"
    ) -> tuple[dict[str, Any], MapNode, Entity]:
        """统一加载当前世界、节点与玩家并校验对局未终结。"""
        world = self.store.get_world()
        if world is None:
            raise RuntimeError("世界尚未初始化")
        current_node = self.store.get_node(world["current_node_id"])
        player = self.store.get_entity(player_id)
        if current_node is None or player is None:
            raise ValueError("节点或玩家不存在")
        _rule_ensure_game_active(world, player)
        return world, current_node, player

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
        return _rule_cleanse_first_negative_status(entity)

    @staticmethod
    def _build_updated_meta(
        world: dict[str, Any], player: Entity, victory_now: bool
    ) -> dict[str, Any]:
        return _rule_build_updated_meta(world, player, victory_now)

    @staticmethod
    def _append_victory_event(
        events_to_append: list[tuple[int, str, dict[str, Any]]],
        version: int,
        victory_now: bool,
        player: Entity,
        current_node: MapNode,
        updated_meta: dict[str, Any],
    ) -> int:
        return _rule_append_victory_event(
            events_to_append, version, victory_now, player, current_node, updated_meta
        )

    @staticmethod
    def _determine_risk_level(event_type: EventType, difficulty: int) -> str:
        return _rule_determine_risk_level(event_type, difficulty)

    @staticmethod
    def _ensure_game_active(world: dict[str, Any], player: Entity) -> None:
        _rule_ensure_game_active(world, player)

    @staticmethod
    def _tick_status_effects(entity: Entity, skip_names: set[str] | None = None) -> None:
        _rule_tick_status_effects(entity, skip_names=skip_names)

    @staticmethod
    def _apply_status_effect(entity: Entity, effect: StatusEffect, max_effects: int = 4) -> None:
        _rule_apply_status_effect(entity, effect, max_effects=max_effects)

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
        worlds_dir=None,
    ) -> dict:
        """从世界观配置初始化全新一局游戏（先在内存中校验并准备全部数据，再单事务原子替换活动对局）。"""
        with self._lock:
            tpl = (
                load_world_template(world_id, worlds_dir)
                if worlds_dir is not None
                else load_world_template(world_id)
            )
            digest = compute_template_digest(tpl)
            inst = self.store.sync_world_instance(tpl.world_id, digest)
            instance_id = inst["instance_id"]
            revision = inst["revision"]

            alloc = allocation or dict(DEFAULT_ALLOCATION)
            attrs = Attributes.from_player_allocation(**alloc)
            max_hp, max_mp = calculate_derived_vitals(attrs)

            if isinstance(map_config, MapGenConfig):
                effective_map_cfg = map_config
            elif isinstance(map_config, dict):
                effective_map_cfg = MapGenConfig.model_validate(map_config)
            else:
                effective_map_cfg = tpl.map_config

            scenario_cfg = tpl.scenario
            if scenario_cfg is not None and scenario_cfg.uses_static_node_anchors:
                if use_random_map is True and map_config is not None:
                    raise ValueError("该剧本包含固定节点锚点 node:<id>，不能与自定义随机地图同时启用")
                should_generate_random = False
            else:
                should_generate_random = (
                    (use_random_map is True)
                    or (map_config is not None)
                    or (not tpl.nodes)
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

            # 若配置了声明式任务/结局规则，在实际生成的地图上再次校验可达性（失败不破坏原局！）
            scenario_runtime: dict[str, Any] | None = None
            if scenario_cfg is not None:
                check_res = validate_scenario_on_map(
                    scenario_cfg,
                    map_nodes,
                    start_node_id,
                    is_dynamic_map=should_generate_random,
                )
                if not check_res["valid"]:
                    first_err = check_res["errors"][0]["message"] if check_res["errors"] else "规则校验失败"
                    raise ValueError(f"剧本规则在当前地图上验证失败：{first_err}")
                scenario_runtime = init_scenario_runtime(
                    scenario_cfg, map_nodes, start_node_id
                )

            run_id = f"run_{uuid.uuid4().hex[:12]}"
            world_meta: dict[str, Any] = {
                "world_id": tpl.world_id,
                "title": tpl.title,
                "genre": tpl.genre,
                "background_prompt": tpl.background_prompt,
                "goal": tpl.goal,
                "map_config": effective_map_cfg.model_dump(mode="json"),
                "game_status": "playing",
                "run_id": run_id,
                "instance_id": instance_id,
                "revision": revision,
                "lore_frozen": True,
                "use_random_map": should_generate_random,
            }
            if scenario_cfg is not None and scenario_runtime is not None:
                world_meta["scenario_config"] = scenario_cfg.model_dump(mode="json")
                world_meta["scenario_runtime"] = scenario_runtime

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

            # 按需为内置剧本一次性初始化默认世界书（仅限内置 ID，自定义世界绝不注入）
            seed_default_lorebooks(self.store, tpl.world_id, instance_id=instance_id)
            # 冻结本局所需世界书切片到独立的 run_lore_chunks 快照
            frozen_lore = self.store.list_knowledge_chunks(
                tpl.world_id, instance_id=instance_id
            )
            if not frozen_lore:
                # 兼容旧数据迁移：仅当该世界尚无带 instance_id 的切片时，读取旧的空 instance_id 切片
                legacy_lore = self.store.list_knowledge_chunks(
                    tpl.world_id, instance_id=""
                )
                if legacy_lore:
                    frozen_lore = legacy_lore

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

            # 单事务原子替换活动对局（任何错误发生前都不会触碰旧局数据）
            self.store.replace_active_run(
                run_id=run_id,
                version=0,
                action_count=0,
                current_node_id=start_node_id,
                entities=[player, *cloned_enemies, *spawned_entities],
                nodes=map_nodes,
                meta=world_meta,
                run_lore_chunks=frozen_lore,
            )
            self._clear_combat_reward_cache()
            self._clear_node_render_cache()

            snapshot = self.get_snapshot()
            start_node_obj = next((n for n in map_nodes if n.node_id == start_node_id), None)
            node_map = {n.node_id: n for n in map_nodes}
            init_neighbors = (
                [node_map[nid] for nid in start_node_obj.neighbor_nodes if nid in node_map]
                if start_node_obj is not None
                else []
            )
            init_entities = {e.entity_id: e for e in [player, *cloned_enemies, *spawned_entities]}

        if start_node_obj is not None and init_neighbors:
            self.prefetch_neighbor_nodes(
                world_meta=world_meta,
                current_node=start_node_obj,
                neighbor_nodes=init_neighbors,
                all_entities=init_entities,
                genre=world_meta.get("genre", "暗黑奇幻"),
            )
        return snapshot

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

        raw_scenario = world_meta.get("scenario_config")
        raw_runtime = world_meta.get("scenario_runtime")
        scenario_cfg = (
            ScenarioConfig.model_validate(raw_scenario)
            if isinstance(raw_scenario, dict)
            else None
        )
        public_scenario = build_public_scenario_state(
            scenario_cfg,
            raw_runtime if isinstance(raw_runtime, dict) else None,
            game_status=game_status,
        )

        # 未处理的剧情卡/终局卡阻止移动
        if (
            move_lock_reason is None
            and isinstance(public_scenario, dict)
            and isinstance(public_scenario.get("pending_event"), dict)
        ):
            pe = public_scenario["pending_event"]
            move_lock_reason = f"请先处理当前剧情抉择「{pe.get('title', '')}」"

        # 公开 world_meta 白名单（排除内部冻结规则、未解锁条件与私密字段）
        public_meta = {
            "world_id": world_meta.get("world_id", ""),
            "title": world_meta.get("title", ""),
            "genre": world_meta.get("genre", ""),
            "background_prompt": world_meta.get("background_prompt", ""),
            "goal": world_meta.get("goal", ""),
            "map_config": world_meta.get("map_config"),
            "game_status": game_status,
            "run_id": world_meta.get("run_id"),
            "instance_id": world_meta.get("instance_id"),
            "revision": world_meta.get("revision"),
            "has_scenario": scenario_cfg is not None,
        }

        return {
            "world": {
                "version": world["version"],
                "action_count": world["action_count"],
                "current_node_id": world["current_node_id"],
            },
            "run_id": world_meta.get("run_id"),
            "instance_id": world_meta.get("instance_id"),
            "revision": world_meta.get("revision"),
            "world_meta": public_meta,
            "game_status": game_status,
            "scenario": public_scenario,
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

            world_meta_pre = dict(world.get("meta") or {})
            pre_rt = world_meta_pre.get("scenario_runtime")
            if isinstance(pre_rt, dict) and isinstance(pre_rt.get("pending_event"), dict):
                raise ValueError(f"请先处理当前剧情抉择「{pre_rt['pending_event'].get('title', '')}」")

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

            world_meta = dict(world.get("meta") or {})
            genre = world_meta.get("genre", "暗黑奇幻")

            # 先同步 V0.2 声明式剧情事件/终点前主动结局，若需暂停则推迟强制战斗生成
            raw_scenario = world_meta.get("scenario_config")
            raw_runtime = world_meta.get("scenario_runtime")
            defer_boss_combat = False
            pending_scenario_event = None
            if isinstance(raw_scenario, dict) and isinstance(raw_runtime, dict):
                sc_cfg = ScenarioConfig.model_validate(raw_scenario)
                pending_scenario_event = sync_scenario_for_node(
                    raw_runtime, sc_cfg, target_node.node_id
                )
                world_meta["scenario_runtime"] = raw_runtime
                defer_boss_combat = should_defer_boss_combat(
                    raw_runtime, sc_cfg, target_node.node_id
                )

            if defer_boss_combat:
                target_node.visited = True
                target_node.event_resolved = True
                target_node.active_event = None
                triggered_event = None
                spawned_entities: list[Entity] = []
            else:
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
                meta=world_meta,
            )

            prefetch_enemies: list[Entity] = []
            if (
                triggered_event is not None
                and triggered_event.event_type == EventType.COMBAT
                and not target_node.event_resolved
                and not target_node.is_boss_node
            ):
                prefetch_enemies = list(self._load_node_enemies(target_node).values())

            neighbor_nodes = [
                n
                for nid in target_node.neighbor_nodes
                if (n := self.store.get_node(nid)) is not None
            ]
            latest_entities = {e.entity_id: e for e in self.store.list_entities()}

            result_payload = {
                "version": new_version,
                "action_count": new_action_count,
                "current_node": target_node.model_dump(mode="json"),
                "triggered_event": triggered_event.model_dump(mode="json") if triggered_event else None,
                "pending_scenario_event": pending_scenario_event,
                "bonus_dice_event": bonus_dice_event,
            }

        # 释放全局锁后在后台线程异步预生成战斗奖励与相邻节点剧情，避免下次交互阻塞等待 LLM
        if prefetch_enemies:
            self.prefetch_combat_rewards(
                world_meta=world_meta,
                node=target_node,
                player=player,
                enemies=prefetch_enemies,
            )
        if neighbor_nodes:
            self.prefetch_neighbor_nodes(
                world_meta=world_meta,
                current_node=target_node,
                neighbor_nodes=neighbor_nodes,
                all_entities=latest_entities,
                genre=genre,
            )

        return result_payload

    def resolve_scenario_choice(
        self,
        *,
        event_id: str,
        choice_id: str,
        run_id: str | None = None,
        expected_version: int | None = None,
        player_id: str = "player_1",
    ) -> dict[str, Any]:
        """执行 V0.2 声明式剧情选择或终局选择 ($ending)，单事务原子落库并防重放。"""
        with self._lock:
            world, current_node, player = self._load_active_context(player_id)
            world_meta = dict(world.get("meta") or {})
            if run_id is not None and world_meta.get("run_id") != run_id:
                raise ConcurrencyError("对局已切换（run_id 不匹配），请刷新后重试")
            if expected_version is not None and world["version"] != expected_version:
                raise ConcurrencyError(
                    f"世界状态版本冲突（期望 version={expected_version}，当前 {world['version']}），请刷新后重试"
                )

            raw_scenario = world_meta.get("scenario_config")
            raw_runtime = world_meta.get("scenario_runtime")
            if not isinstance(raw_scenario, dict) or not isinstance(raw_runtime, dict):
                raise ValueError("当前对局未配置自定义任务与结局规则")

            sc_cfg = ScenarioConfig.model_validate(raw_scenario)
            runtime_copy = dict(raw_runtime)
            outcome = apply_scenario_choice(
                runtime=runtime_copy,
                scenario=sc_cfg,
                current_node_id=current_node.node_id,
                event_id=event_id,
                choice_id=choice_id,
            )

            world_meta["scenario_runtime"] = runtime_copy
            victory_now = bool(outcome["victory_now"])
            if victory_now:
                world_meta["game_status"] = "victory"

            spawned_entities: list[Entity] = []
            nodes_to_save: list[MapNode] = []
            if outcome["start_boss_combat"] and not victory_now:
                all_entities = {e.entity_id: e for e in self.store.list_entities()}
                current_node.event_resolved = False
                _, spawned_entities = self._prepare_node_event(
                    current_node,
                    all_entities=all_entities,
                    genre=world_meta.get("genre", "暗黑奇幻"),
                    world_meta=world_meta,
                    prev_node_name=None,
                )
                nodes_to_save.append(current_node)

            new_version = world["version"] + 1
            events_to_append: list[tuple[int, str, dict[str, Any]]] = [
                (
                    new_version,
                    "scenario_choice",
                    {
                        "event_id": event_id,
                        "choice_id": choice_id,
                        "summary": outcome["summary"],
                        "ending": outcome["ending"],
                    },
                )
            ]
            if victory_now:
                new_version = self._append_victory_event(
                    events_to_append,
                    new_version,
                    True,
                    player,
                    current_node,
                    world_meta,
                )

            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=current_node.node_id,
                expected_version=world["version"],
                entities=spawned_entities,
                nodes=nodes_to_save,
                events=events_to_append,
                meta=world_meta,
            )
            return {
                "version": new_version,
                "event_id": event_id,
                "choice_id": choice_id,
                "summary": outcome["summary"],
                "victory": victory_now,
                "ending": outcome["ending"],
                "start_boss_combat": outcome["start_boss_combat"],
                "next_pending_event": outcome["next_pending"],
            }
