from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
import random
import threading
import time
from typing import Any
import uuid

from app.core.dice import CheckOutcome
from app.core.event_templates import ENCOUNTER_SCENARIOS, RANDOM_EVENT_TEMPLATES
from app.core.models import (
    Entity,
    EventChoice,
    EventType,
    Item,
    MapNode,
    NodeEvent,
    NodeType,
    ShopOffer,
    StatusEffect,
    VALID_ATTRS,
)
from app.core.node_renderer import (
    fallback_node_description,
    fallback_node_name,
    render_node_content_via_llm,
)
from app.core.rag import retrieve_game_context
from app.services.rules.entity_rules import (
    check_stress_threshold as _rule_check_stress_threshold,
    get_move_lock_reason as _rule_get_move_lock_reason,
)
from app.services.rules.node_rules import (
    build_random_enemy as _rule_build_random_enemy,
    build_shop_offers as _rule_build_shop_offers,
    build_treasure_choices as _rule_build_treasure_choices,
    fallback_relic_items as _rule_fallback_relic_items,
)

_NODE_PREFETCH_TTL_SECONDS = 1800.0
_MAX_PREFETCH_NEIGHBORS = 3


@dataclass
class _NodeRenderPrefetch:
    """相邻未访问节点后台预渲染缓存条目"""

    future: Future[dict[str, str]]
    encounter_scenario: dict[str, Any] | None = None
    created_at: float = field(default_factory=time.monotonic)


class EventMixin:
    """节点随机事件准备、奖励骰与结构化遭遇选择模块"""

    def _ensure_node_render_runtime(
        self,
    ) -> tuple[ThreadPoolExecutor, threading.Lock, dict[tuple[str, str], _NodeRenderPrefetch]]:
        executor = getattr(self, "_reward_executor", None)
        if executor is None:
            executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="combat-reward")
            self._reward_executor = executor
        lock = getattr(self, "_node_render_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._node_render_lock = lock
        cache = getattr(self, "_node_render_cache", None)
        if cache is None:
            cache = {}
            self._node_render_cache = cache
        return executor, lock, cache

    def _clear_node_render_cache(self, cache_key: tuple[str, str] | None = None) -> None:
        _, lock, cache = self._ensure_node_render_runtime()
        with lock:
            if cache_key is None:
                cache.clear()
            else:
                cache.pop(cache_key, None)

    def _pop_node_render_prefetch(
        self, world_id: str, node_id: str
    ) -> _NodeRenderPrefetch | None:
        _, lock, cache = self._ensure_node_render_runtime()
        with lock:
            entry = cache.pop((world_id, node_id), None)
        if entry is None:
            return None
        if (time.monotonic() - entry.created_at) >= _NODE_PREFETCH_TTL_SECONDS:
            return None
        return entry

    @staticmethod
    def _resolve_node_event_type(node: MapNode) -> EventType:
        if node.is_boss_node or node.special_tag == "ambush" or node.node_type == NodeType.COMBAT:
            return EventType.COMBAT
        if node.node_type == NodeType.TOWN:
            return EventType.REST
        if node.node_type == NodeType.SHOP:
            return EventType.SHOP
        if node.node_type == NodeType.TREASURE:
            return EventType.TREASURE
        return EventType.ENCOUNTER

    def _render_node_via_llm_safe(
        self,
        *,
        world_meta: dict[str, Any],
        genre: str,
        node: MapNode,
        chosen_type: EventType,
        prev_node_name: str | None,
        existing_enemy_names: list[str],
        need_enemy_name: bool,
        scenario_title: str | None = None,
        scenario_description: str | None = None,
        scenario_choices: list[str] | None = None,
    ) -> dict[str, str]:
        """无副作用执行 RAG 检索与节点剧情 LLM 渲染，供后台预渲染与同步兜底共用"""
        if self.llm_provider is None:
            return {}
        try:
            rag_context: list[str] = []
            store_ref = getattr(self, "store", None)
            if store_ref is not None:
                rag_query = " ".join(
                    part
                    for part in [
                        str((world_meta or {}).get("title") or ""),
                        genre,
                        prev_node_name or "",
                        node.node_type.value,
                        chosen_type.value,
                        "首领" if node.is_boss_node else "",
                    ]
                    if part
                )
                hits = retrieve_game_context(
                    store_ref,
                    query=rag_query,
                    world_meta=world_meta or {"genre": genre},
                    top_k=3,
                    scope="gm",
                    current_node_id=node.node_id,
                )
                rag_context = [
                    f"[{h['source_label']}] {h['content'][:180]}"
                    for h in hits
                ]
            llm = self.llm_provider()
            return render_node_content_via_llm(
                llm,
                world_meta=world_meta or {"genre": genre},
                node=node,
                event_type=chosen_type,
                prev_node_name=prev_node_name,
                existing_enemy_names=existing_enemy_names,
                need_enemy_name=need_enemy_name,
                rag_context=rag_context,
                scenario_title=scenario_title,
                scenario_description=scenario_description,
                scenario_choices=scenario_choices,
            )
        except Exception:
            return {}

    def prefetch_neighbor_nodes(
        self,
        *,
        world_meta: dict[str, Any],
        current_node: MapNode,
        neighbor_nodes: list[MapNode],
        all_entities: dict[str, Entity],
        genre: str = "暗黑奇幻",
    ) -> None:
        """在后台线程池异步预渲染当前节点的相邻未访问节点剧情（完全在 self._lock 之外运行）"""
        if self.llm_provider is None or not neighbor_nodes:
            return
        world_id = str((world_meta or {}).get("world_id") or "default")
        executor, lock, cache = self._ensure_node_render_runtime()
        meta_copy = dict(world_meta or {"genre": genre})
        now = time.monotonic()

        submitted = 0
        for nb in neighbor_nodes:
            if submitted >= _MAX_PREFETCH_NEIGHBORS:
                break
            if nb.visited or nb.content_generated or nb.active_event is not None or nb.event_resolved:
                continue
            cache_key = (world_id, nb.node_id)
            with lock:
                existing = cache.get(cache_key)
                if existing is not None and (now - existing.created_at) < _NODE_PREFETCH_TTL_SECONDS:
                    continue

            chosen_type = self._resolve_node_event_type(nb)
            alive_preset = [
                eid for eid in nb.enemy_ids if eid in all_entities and all_entities[eid].is_alive
            ]
            existing_enemy_names = (
                [all_entities[eid].name for eid in alive_preset]
                if chosen_type == EventType.COMBAT
                else []
            )
            need_enemy_name = chosen_type == EventType.COMBAT and not alive_preset

            scenario: dict[str, Any] | None = None
            sc_title: str | None = None
            sc_desc: str | None = None
            sc_choices: list[str] | None = None
            if chosen_type == EventType.ENCOUNTER:
                scenario = random.choice(ENCOUNTER_SCENARIOS)
                sc_title = scenario["title"]
                sc_desc = scenario["description"]
                sc_choices = [f"{c['label']}：{c['description']}" for c in scenario["choices"]]

            node_copy = nb.model_copy(deep=True)
            fut = executor.submit(
                self._render_node_via_llm_safe,
                world_meta=meta_copy,
                genre=genre,
                node=node_copy,
                chosen_type=chosen_type,
                prev_node_name=current_node.node_name,
                existing_enemy_names=existing_enemy_names,
                need_enemy_name=need_enemy_name,
                scenario_title=sc_title,
                scenario_description=sc_desc,
                scenario_choices=sc_choices,
            )
            with lock:
                cache[cache_key] = _NodeRenderPrefetch(
                    future=fut,
                    encounter_scenario=scenario,
                    created_at=now,
                )
            submitted += 1

    @staticmethod
    def _build_random_enemy(
        node: MapNode, genre: str, enemy_strength: float = 1.0
    ) -> Entity:
        return _rule_build_random_enemy(node, genre=genre, enemy_strength=enemy_strength)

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

        # 明确节点类型的体验承诺：城镇→休整、战斗→战斗、事件→遭遇；仅在显式标注 ambush 时例外
        alive_preset = [
            eid for eid in node.enemy_ids if eid in all_entities and all_entities[eid].is_alive
        ]
        chosen_type = self._resolve_node_event_type(node)
        world_id = str((world_meta or {}).get("world_id") or "default")
        prefetched = (
            self._pop_node_render_prefetch(world_id, node.node_id)
            if not node.content_generated
            else None
        )

        choices: list[EventChoice] = []
        shop_offers: list[ShopOffer] = []
        treasure_choices: list[Item] = []
        if chosen_type == EventType.ENCOUNTER:
            scenario = (
                prefetched.encounter_scenario
                if (prefetched is not None and prefetched.encounter_scenario is not None)
                else random.choice(ENCOUNTER_SCENARIOS)
            )
            title = scenario["title"]
            desc = scenario["description"]
            choices = [EventChoice.model_validate(c) for c in scenario["choices"]]
        else:
            title, desc = random.choice(RANDOM_EVENT_TEMPLATES[chosen_type])
            if chosen_type == EventType.COMBAT and (node.risk_level == "elite" or node.special_tag == "elite"):
                title = "精英遭遇战"
                desc = "强悍的精英敌人盘踞在此处，击败它将获得更丰厚的战利品！"

        spawned_entities: list[Entity] = []
        spawned_enemy: Entity | None = None
        existing_enemy_names: list[str] = []
        player_ent = all_entities.get("player_1")

        enemy_strength = float(
            ((world_meta or {}).get("map_config") or {}).get("enemy_strength", 1.0)
        )
        if chosen_type == EventType.COMBAT:
            if alive_preset:
                node.enemy_ids = alive_preset
                existing_enemy_names = [all_entities[eid].name for eid in alive_preset]
                for eid in alive_preset:
                    if all_entities[eid].next_intent is None:
                        all_entities[eid].next_intent = self._build_enemy_intent(
                            all_entities[eid], player_ent
                        )
            else:
                spawned_enemy = self._build_random_enemy(
                    node, genre=genre, enemy_strength=enemy_strength
                )
                spawned_enemy.next_intent = self._build_enemy_intent(spawned_enemy, player_ent)
                spawned_entities.append(spawned_enemy)
                node.enemy_ids = [spawned_enemy.entity_id]
                existing_enemy_names = [spawned_enemy.name]
        else:
            node.enemy_ids = []

        if chosen_type == EventType.SHOP:
            shop_offers = self._build_shop_offers(node, world_meta or {"genre": genre}, player_ent)
        elif chosen_type == EventType.TREASURE:
            treasure_choices = self._build_treasure_choices(
                node, world_meta or {"genre": genre}, player_ent
            )

        if not node.content_generated:
            rendered: dict[str, str] = {}
            if prefetched is not None:
                try:
                    rendered = prefetched.future.result() or {}
                except Exception:
                    rendered = {}
            elif self.llm_provider is not None:
                rendered = self._render_node_via_llm_safe(
                    world_meta=world_meta or {"genre": genre},
                    genre=genre,
                    node=node,
                    chosen_type=chosen_type,
                    prev_node_name=prev_node_name,
                    existing_enemy_names=existing_enemy_names,
                    need_enemy_name=spawned_enemy is not None,
                    scenario_title=title if chosen_type == EventType.ENCOUNTER else None,
                    scenario_description=desc if chosen_type == EventType.ENCOUNTER else None,
                    scenario_choices=[f"{c.label}：{c.description}" for c in choices]
                    if chosen_type == EventType.ENCOUNTER
                    else None,
                )

            avoid_names: set[str] = set()
            if prev_node_name:
                avoid_names.add(prev_node_name)
            store_ref = getattr(self, "store", None)
            if store_ref is not None:
                try:
                    avoid_names.update(
                        n.node_name for n in store_ref.list_nodes() if n.node_id != node.node_id
                    )
                except Exception:
                    pass
            node.node_name = rendered.get("node_name") or fallback_node_name(
                node, genre, avoid_names=avoid_names
            )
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
            choices=choices,
            shop_offers=shop_offers,
            treasure_choices=treasure_choices,
        )
        node.active_event = evt
        node.event_resolved = False
        return evt, spawned_entities

    @staticmethod
    def _fallback_relic_items(count: int, genre: str) -> list[Item]:
        return _rule_fallback_relic_items(count, genre)

    def _build_shop_offers(
        self, node: MapNode, world_meta: dict[str, Any], player: Entity | None
    ) -> list[ShopOffer]:
        return _rule_build_shop_offers(
            node, world_meta, player, safe_generate_loot_fn=self._safe_generate_loot
        )

    def _build_treasure_choices(
        self, node: MapNode, world_meta: dict[str, Any], player: Entity | None
    ) -> list[Item]:
        return _rule_build_treasure_choices(
            node, world_meta, player, safe_generate_loot_fn=self._safe_generate_loot
        )

    def _check_stress_threshold(self, player: Entity) -> dict[str, Any] | None:
        return _rule_check_stress_threshold(player, roll_fn=self._roll_check)

    @staticmethod
    def _get_move_lock_reason(
        current_node: MapNode, all_entities: dict[str, Entity]
    ) -> str | None:
        return _rule_get_move_lock_reason(current_node, all_entities)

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

    def resolve_event_choice(self, choice_id: str, player_id: str = "player_1") -> dict:
        """执行事件节点的结构化方案（成功或失败均推进并结算事件，杜绝无限重试）"""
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
                raise ValueError(f"【{current_node.node_name}】的事件已结束，请前往其他区域")
            if evt.event_type != EventType.ENCOUNTER:
                raise ValueError("当前节点不是可选择的遭遇事件")

            choice = next((c for c in evt.choices if c.choice_id == choice_id), None)
            if choice is None:
                raise ValueError(f"当前事件不存在方案: {choice_id}")

            roll_payload: dict[str, Any] | None = None
            hp_delta = 0
            mp_delta = 0
            supplies_delta = 0
            stress_delta = 0
            added_status: str | None = None
            dropped_loot: list[dict] = []
            learned_skill: dict | None = None
            pending_skill: dict | None = None
            is_success = True

            if choice.choice_type == "cost":
                if player.supplies < choice.supply_cost:
                    raise ValueError(
                        f"补给不足！执行「{choice.label}」需要 {choice.supply_cost} 补给，当前仅剩 {player.supplies}"
                    )
                player.supplies -= choice.supply_cost
                supplies_delta = -choice.supply_cost
                stress_relief = 12 if choice.reward_type == "calm" else 4
                before_s = player.stress
                player.stress = max(0, player.stress - stress_relief)
                stress_delta = player.stress - before_s
                summary = f"选择「{choice.label}」：补给 {supplies_delta}，压力 {stress_delta}，安全通过"

            elif choice.choice_type == "retreat":
                before_s = player.stress
                player.stress = min(player.max_stress, player.stress + choice.stress_delta_on_fail)
                stress_delta = player.stress - before_s
                summary = f"选择「{choice.label}」：压力 +{stress_delta}，谨慎撤离"

            else:
                attr_name = choice.attr_name or "intelligence"
                effective_attrs = player.get_effective_attributes()
                attr_value = getattr(effective_attrs, attr_name)
                eff_diff = max(0, current_node.difficulty + choice.difficulty_mod)
                roll_res = self._roll_check(
                    attr_value,
                    extra_dice=player.extra_dice,
                    difficulty=eff_diff,
                )
                outcome = roll_res["outcome"]
                roll_payload = {
                    **roll_res,
                    "actor_name": f"{player.name}({choice.label})",
                    "attr_name": attr_name,
                    "outcome": outcome.value,
                }
                is_success = outcome in (
                    CheckOutcome.CRITICAL_SUCCESS,
                    CheckOutcome.SUCCESS,
                    CheckOutcome.HARD_SUCCESS,
                )

                if is_success:
                    # 按方案奖励类型发放明确收益
                    if choice.reward_type == "supply":
                        before_sup = player.supplies
                        gain = 4 if outcome == CheckOutcome.CRITICAL_SUCCESS else 3
                        player.supplies = min(player.max_supplies, player.supplies + gain)
                        supplies_delta = player.supplies - before_sup
                    elif choice.reward_type == "heal":
                        heal_amt = 30 if outcome == CheckOutcome.CRITICAL_SUCCESS else 22
                        hp_delta = min(player.max_hp - player.hp, heal_amt)
                        player.hp += hp_delta
                        before_s = player.stress
                        player.stress = max(0, player.stress - 10)
                        stress_delta = player.stress - before_s
                    elif choice.reward_type == "calm":
                        before_s = player.stress
                        player.stress = max(0, player.stress - 18)
                        stress_delta = player.stress - before_s
                        before_sup = player.supplies
                        player.supplies = min(player.max_supplies, player.supplies + 2)
                        supplies_delta = player.supplies - before_sup

                    if choice.choice_id == "intimidate_loot":
                        before_sup = player.supplies
                        player.supplies = min(player.max_supplies, player.supplies + 1)
                        supplies_delta += player.supplies - before_sup

                    if choice.reward_type in ("loot", "rare_loot", "supply"):
                        loot_count = (
                            2
                            if choice.reward_type == "rare_loot"
                            or outcome == CheckOutcome.CRITICAL_SUCCESS
                            else 1
                        )
                        if choice.reward_type == "supply" and choice.choice_id == "pick_lock":
                            loot_count = 1 if outcome == CheckOutcome.CRITICAL_SUCCESS else 0
                        if loot_count > 0:
                            context_desc = f"玩家在【{current_node.node_name}】({evt.title})选择「{choice.label}」成功"
                            new_items, _ = self._safe_generate_loot(
                                world=world,
                                fortune_value=effective_attrs.fortune
                                + (15 if choice.reward_type == "rare_loot" else 0),
                                count=loot_count,
                                context=context_desc,
                            )
                            if new_items:
                                player.inventory.pending_loot.extend(new_items)
                                dropped_loot = [i.model_dump(mode="json") for i in new_items]

                    if choice.choice_id == "decipher_rune":
                        mp_delta = min(player.max_mp - player.mp, 15)
                        player.mp += mp_delta

                    if stress_delta == 0:
                        before_s = player.stress
                        player.stress = max(0, player.stress - 6)
                        stress_delta = player.stress - before_s

                    skill_chance = 1.0 if outcome == CheckOutcome.CRITICAL_SUCCESS else 0.35
                    if player.is_alive and random.random() <= skill_chance:
                        existing = [s.name for s in player.skills] + [
                            s.name for s in player.pending_skills
                        ]
                        new_skill = self._safe_generate_skill(
                            context=f"在【{current_node.node_name}】完成「{choice.label}」后领悟的技能",
                            world_meta=world.get("meta") or {},
                            preferred_attr=attr_name,
                            existing_names=existing,
                        )
                        learned_skill, pending_skill = self._grant_skill_to_player(player, new_skill)

                    parts = [f"「{choice.label}」成功"]
                    if hp_delta > 0:
                        parts.append(f"+{hp_delta}HP")
                    if mp_delta > 0:
                        parts.append(f"+{mp_delta}MP")
                    if supplies_delta > 0:
                        parts.append(f"+{supplies_delta}补给")
                    if stress_delta < 0:
                        parts.append(f"压力{stress_delta}")
                    if dropped_loot:
                        parts.append(f"战利品×{len(dropped_loot)}")
                    summary = "，".join(parts)
                else:
                    is_crit_fail = outcome == CheckOutcome.CRITICAL_FAILURE
                    loss = choice.hp_loss_on_fail + (6 if is_crit_fail else 0)
                    hp_delta = -min(player.hp, loss)
                    player.hp = max(0, player.hp - loss)
                    if player.hp == 0:
                        player.is_alive = False

                    st_add = choice.stress_delta_on_fail + (8 if is_crit_fail else 0)
                    before_s = player.stress
                    player.stress = min(player.max_stress, player.stress + st_add)
                    stress_delta = player.stress - before_s

                    if is_crit_fail and player.is_alive:
                        ef = StatusEffect(name="轻伤", modifier={attr_name: -8}, duration=3)
                        self._apply_status_effect(player, ef)
                        added_status = ef.name

                    parts = [f"「{choice.label}」{'大失败' if is_crit_fail else '失败'}"]
                    if hp_delta < 0:
                        parts.append(f"{hp_delta}HP")
                    if stress_delta > 0:
                        parts.append(f"压力+{stress_delta}")
                    if added_status:
                        parts.append(f"获得「{added_status}」")
                    summary = "，".join(parts)

            # 特殊分支演进：武力威慑拾荒者失败时，动态转入伏击战斗（TRPG Encounter → Combat 闭环）
            spawned_ambush: list[Entity] = []
            stress_event = self._check_stress_threshold(player)
            if stress_event:
                summary += f"；{stress_event['summary']}"

            if choice.choice_id == "intimidate_loot" and not is_success and player.is_alive:
                world_meta = world.get("meta") or {}
                genre = str(world_meta.get("genre") or "暗黑奇幻")
                enemy_strength = float((world_meta.get("map_config") or {}).get("enemy_strength", 1.0))
                ambush_enemy = self._build_random_enemy(
                    current_node, genre=genre, enemy_strength=enemy_strength
                )
                ambush_enemy.name = "愤怒的拾荒者"
                ambush_enemy.next_intent = self._build_enemy_intent(ambush_enemy, player)
                spawned_ambush.append(ambush_enemy)
                current_node.enemy_ids = [ambush_enemy.entity_id]
                evt.event_type = EventType.COMBAT
                evt.title = "交涉破裂 · 遭遇伏击"
                evt.description = f"你的威慑彻底激怒了「{ambush_enemy.name}」，对方拔出武器扑了上来！"
                evt.choices = []
                evt.resolved = False
                current_node.active_event = evt
                current_node.event_resolved = False
                summary += "，对方被彻底激怒并转入战斗！"
            else:
                # 无论成功、失败或绕行，事件状态均确定性推进并结束，禁止无限原样重掷
                evt.resolved = True
                evt.resolution_summary = summary
                current_node.active_event = evt
                current_node.event_resolved = True

            skip_statuses = {added_status} if added_status else set()
            if stress_event:
                skip_statuses.add(stress_event["status_name"])
            self._tick_status_effects(player, skip_names=skip_statuses or None)

            updated_meta = dict(world.get("meta") or {})
            if not player.is_alive:
                updated_meta["game_status"] = "defeat"

            new_version = world["version"] + 1
            payload = {
                "choice_id": choice.choice_id,
                "choice_label": choice.label,
                "choice_type": choice.choice_type,
                "is_success": is_success,
                "roll_result": roll_payload,
                "hp_delta": hp_delta,
                "mp_delta": mp_delta,
                "supplies_delta": supplies_delta,
                "stress_delta": stress_delta,
                "added_status": added_status,
                "dropped_loot": dropped_loot,
                "learned_skill": learned_skill,
                "pending_skill": pending_skill,
                "event_resolved": True,
                "summary": summary,
            }
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player, *spawned_ambush],
                nodes=[current_node],
                events=[(new_version, "event_choice", payload)],
                meta=updated_meta,
            )
            return {"version": new_version, **payload}
