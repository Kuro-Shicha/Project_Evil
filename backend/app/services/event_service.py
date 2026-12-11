import random
from typing import Any
import uuid

from app.core.dice import CheckOutcome
from app.core.event_templates import ENCOUNTER_SCENARIOS, RANDOM_EVENT_TEMPLATES
from app.core.models import (
    Attributes,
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

# 不同风险等级在自由检定失败时的确定性代价
RISK_HP_PENALTY = {
    "low": {"failure": 0, "critical_failure": 5},
    "medium": {"failure": 8, "critical_failure": 15},
    "high": {"failure": 15, "critical_failure": 25},
}


class EventMixin:
    """节点随机事件准备、自由属性检定、休整、奖励骰与 NPC 对话模块"""

    def _build_random_enemy(
        self, node: MapNode, genre: str, enemy_strength: float = 1.0
    ) -> Entity:
        """动态构造匹配节点难度与敌人强度倍率的普通敌人、精英或终局首领（避免强度二次叠加，确保 Boss > 精英 > 普通）"""
        is_cyber = "赛博" in genre
        strength_mult = max(0.5, min(2.0, float(enemy_strength)))
        # 还原未乘强度倍率的基础深度难度，避免 map_generator 与此处二次叠乘
        base_diff = max(0, int(round(node.difficulty / strength_mult)))

        if node.is_boss_node:
            names = (
                ["失控重装机甲", "黑冰核心守卫", "义体领主"]
                if is_cyber
                else ["腐化深渊领主", "血斧督军", "古墓骸骨王"]
            )
            name = random.choice(names)
            base_stat = max(56, min(72, 48 + base_diff))
            base_hp = max(120, 105 + base_diff * 3)
            mp_val = 40
            dice = [6, 6]
        elif node.risk_level == "elite" or node.special_tag == "elite":
            names = (
                ["重装猎杀者", "精英黑冰特工", "改造狂战士"]
                if is_cyber
                else ["精英血棘骑士", "暗影处刑官", "深渊猎手"]
            )
            name = random.choice(names)
            diff = max(4, base_diff)
            base_stat = max(42, min(64, 42 + diff))
            base_hp = max(72, 76 + diff * 3)
            mp_val = 30
            dice = [6, 4]
        else:
            names = (
                ["失控巡逻机", "义体劫匪", "黑市雇佣兵"]
                if is_cyber
                else ["游荡劫匪", "潜伏暗影兽", "腐化哨兵"]
            )
            name = random.choice(names)
            base_stat = max(32, min(56, 34 + base_diff))
            base_hp = max(46, 52 + base_diff * 2)
            mp_val = 20
            dice = [4] if base_diff < 10 else [4, 6]

        stat_val = max(18, min(92, int(round(base_stat * strength_mult))))
        max_hp = max(25, int(round(base_hp * strength_mult)))
        return Entity(
            entity_id=f"enemy_{'boss' if node.is_boss_node else 'rand'}_{uuid.uuid4().hex[:6]}",
            name=name,
            is_player=False,
            attributes=Attributes(
                strength=stat_val,
                dexterity=max(18, min(92, stat_val - 2)),
                intelligence=max(18, min(92, stat_val - 6)),
                fortune=max(18, min(85, int(round(30 * strength_mult)))),
                will=max(18, min(92, stat_val - 4)),
                tolerance=stat_val,
            ),
            hp=max_hp,
            max_hp=max_hp,
            mp=mp_val,
            max_mp=mp_val,
            is_alive=True,
            extra_dice=dice,
            status_effects=[],
        )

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
        if node.is_boss_node or node.special_tag == "ambush" or node.node_type == NodeType.COMBAT:
            chosen_type = EventType.COMBAT
        elif node.node_type == NodeType.TOWN:
            chosen_type = EventType.REST
        elif node.node_type == NodeType.SHOP:
            chosen_type = EventType.SHOP
        elif node.node_type == NodeType.TREASURE:
            chosen_type = EventType.TREASURE
        else:
            chosen_type = EventType.ENCOUNTER

        choices: list[EventChoice] = []
        shop_offers: list[ShopOffer] = []
        treasure_choices: list[Item] = []
        if chosen_type == EventType.ENCOUNTER:
            scenario = random.choice(ENCOUNTER_SCENARIOS)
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
            if self.llm_provider is not None:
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
                    rendered = render_node_content_via_llm(
                        llm,
                        world_meta=world_meta or {"genre": genre},
                        node=node,
                        event_type=chosen_type,
                        prev_node_name=prev_node_name,
                        existing_enemy_names=existing_enemy_names,
                        need_enemy_name=spawned_enemy is not None,
                        rag_context=rag_context,
                        scenario_title=title if chosen_type == EventType.ENCOUNTER else None,
                        scenario_description=desc if chosen_type == EventType.ENCOUNTER else None,
                        scenario_choices=[f"{c.label}：{c.description}" for c in choices]
                        if chosen_type == EventType.ENCOUNTER
                        else None,
                    )
                except Exception:
                    rendered = {}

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
        """当 LLM 离线或超时时，为行商/遗物宝箱提供确定性异形遗物兜底，绝不出现空箱"""
        is_cyber = "赛博" in genre
        pool = (
            [
                ("神经超频芯片", "旧纪元军用接口模块，提升反应与算力。", "rare", [[1, 0], [1, 1]], {"dexterity": 6, "intelligence": 5}),
                ("钛合金护腕", "边缘磨损的重型外骨骼组件，强化耐受与力量。", "rare", [[1, 1], [0, 1]], {"tolerance": 7, "strength": 5}),
                ("幸运数据骰", "内置伪随机干扰器的黑市饰品。", "epic", [[0, 1, 0], [1, 1, 1], [0, 1, 0]], {"fortune": 9, "will": 6}),
                ("便携稳压核", "稳定神经负荷的微型装置。", "common", [[1, 1]], {"will": 4}),
            ]
            if is_cyber
            else [
                ("缺口战斧", "刃口卷边的老兵重斧，挥砍势大力沉。", "rare", [[1, 1, 1], [0, 1, 0]], {"strength": 7, "tolerance": 4}),
                ("银纹短匕", "轻巧平衡的林间猎刃，出招极快。", "rare", [[1, 0], [1, 1]], {"dexterity": 7, "fortune": 4}),
                ("古铜圣徽", "刻有残缺铭文的护身遗物，稳固心神与魔力。", "epic", [[0, 1, 0], [1, 1, 1], [0, 1, 0]], {"intelligence": 8, "will": 7}),
                ("粗糙护符", "用兽骨与麻绳编织的旧护符。", "common", [[1, 1]], {"fortune": 4}),
            ]
        )
        chosen = random.sample(pool, k=min(count, len(pool)))
        return [
            Item(
                item_id=f"relic_{uuid.uuid4().hex[:6]}",
                name=name,
                description=desc,
                rarity=rarity,  # type: ignore[arg-type]
                item_type="gear",
                width=len(shape[0]),
                height=len(shape),
                shape=shape,
                modifiers=mods,
            )
            for name, desc, rarity, shape, mods in chosen
        ]

    def _build_shop_offers(
        self, node: MapNode, world_meta: dict[str, Any], player: Entity | None
    ) -> list[ShopOffer]:
        """构建行商补给站的确定性商品列表（遗物 + 消耗品 + 补给 + 净化服务）"""
        fortune_val = player.get_effective_attributes().fortune if player else 40
        items, _ = self._safe_generate_loot(
            world={"meta": world_meta},
            fortune_value=fortune_val,
            count=2,
            context=f"【{node.node_name}】行商摊位出售的异形装备",
        )
        if not items:
            items = self._fallback_relic_items(2, str(world_meta.get("genre") or ""))
        offers: list[ShopOffer] = []
        rarity_price = {"common": 45, "rare": 75, "epic": 115}
        for idx, it in enumerate(items):
            offers.append(
                ShopOffer(
                    offer_id=f"offer_item_{idx}_{uuid.uuid4().hex[:4]}",
                    kind="item",
                    label=it.name,
                    description=it.description,
                    price=rarity_price.get(it.rarity, 55),
                    item=it,
                )
            )
        potion = Item(
            item_id=f"shop_pot_{uuid.uuid4().hex[:6]}",
            name="便携急救剂",
            description="战斗中可作为快速动作服用，恢复 30 HP 与 15 MP。",
            rarity="common",
            item_type="consumable",
            heal_hp=30,
            heal_mp=15,
            width=1,
            height=1,
            shape=[[1]],
        )
        offers.append(
            ShopOffer(
                offer_id=f"offer_pot_{uuid.uuid4().hex[:4]}",
                kind="item",
                label=potion.name,
                description=potion.description,
                price=30,
                item=potion,
            )
        )
        offers.append(
            ShopOffer(
                offer_id=f"offer_sup_{uuid.uuid4().hex[:4]}",
                kind="supply",
                label="远征补给包",
                description="补充 +4 份远征补给，保障后续深层行军。",
                price=25,
            )
        )
        offers.append(
            ShopOffer(
                offer_id=f"offer_cln_{uuid.uuid4().hex[:4]}",
                kind="cleanse",
                label="精神净化服务",
                description="清除 1 个负面状态并降低 30 点压力。",
                price=35,
            )
        )
        return offers

    def _build_treasure_choices(
        self, node: MapNode, world_meta: dict[str, Any], player: Entity | None
    ) -> list[Item]:
        """构建遗物宝箱的 3 选 1 异形道具列表（离线时自动降级到本地异形遗物池）"""
        fortune_val = (player.get_effective_attributes().fortune if player else 40) + 15
        items, _ = self._safe_generate_loot(
            world={"meta": world_meta},
            fortune_value=fortune_val,
            count=3,
            context=f"【{node.node_name}】遗物宝箱中的珍藏道具",
        )
        if len(items) < 3:
            extra = self._fallback_relic_items(3 - len(items), str(world_meta.get("genre") or ""))
            items.extend(extra)
        return items[:3]

    def _check_stress_threshold(self, player: Entity) -> dict[str, Any] | None:
        """压力达到上限时触发意志临界检定：大成功→顿悟（强力增益+清压），否则→崩溃（全属性减益）"""
        if not player.is_player or not player.is_alive or player.stress < player.max_stress:
            return None
        will_val = player.get_effective_attributes().will
        res = self._roll_check(will_val, extra_dice=player.extra_dice, difficulty=5)
        outcome = res["outcome"]
        if outcome == CheckOutcome.CRITICAL_SUCCESS:
            player.stress = 0
            player.mp = player.max_mp
            buff = StatusEffect(
                name="顿悟",
                modifier={a: 10 for a in VALID_ATTRS},
                duration=3,
            )
            self._apply_status_effect(player, buff)
            return {
                "kind": "virtue",
                "status_name": "顿悟",
                "summary": "心智突破极限！触发「顿悟」：全属性 +10（3回合）、MP 回满、压力清零！",
                "roll": {**res, "actor_name": f"{player.name}(心智检定)", "attr_name": "will", "outcome": outcome.value},
            }
        player.stress = 70
        debuff = StatusEffect(
            name="崩溃",
            modifier={a: -8 for a in VALID_ATTRS},
            duration=3,
        )
        self._apply_status_effect(player, debuff)
        return {
            "kind": "affliction",
            "status_name": "崩溃",
            "summary": "压力过载！陷入「崩溃」：全属性 -8（3回合），压力回落至 70。",
            "roll": {**res, "actor_name": f"{player.name}(心智检定)", "attr_name": "will", "outcome": outcome.value},
        }

    def _get_move_lock_reason(
        self, current_node: MapNode, all_entities: dict[str, Entity]
    ) -> str | None:
        """检查当前节点的随机事件是否已结束，未结束前禁止离开该节点"""
        if current_node.event_resolved:
            return None
        evt = current_node.active_event
        if evt is None:
            return None
        if evt.event_type == EventType.COMBAT:
            alive_enemies = [
                all_entities[eid].name
                for eid in current_node.enemy_ids
                if eid in all_entities and all_entities[eid].is_alive
            ]
            if alive_enemies:
                return f"【{current_node.node_name}】的随机战斗事件尚未结束（存活敌人：{'、'.join(alive_enemies)}），击败前无法离开"
            return None
        return f"【{current_node.node_name}】的随机事件「{evt.title}」尚未结束，必须先处理完才能离开"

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

    def town_rest(self, player_id: str = "player_1") -> dict:
        """聊天指令休整入口：严格复用城镇有限整备配额（camp_rest），防止绕过次数上限叠加收益"""
        res = self.town_action(action_type="camp_rest", player_id=player_id)
        return {
            **res,
            "cleared_effects": [res["cleared_status"]] if res.get("cleared_status") else [],
        }

    def town_action(
        self,
        action_type: str,
        player_id: str = "player_1",
        skill_id: str | None = None,
    ) -> dict:
        """营火/城镇有限整备操作：camp_rest(休整) / resupply(补给) / calm_mind(减压) / upgrade_skill(磨砺战技) / leave_town(启程)"""
        valid_actions = ("camp_rest", "resupply", "calm_mind", "upgrade_skill", "leave_town")
        if action_type not in valid_actions:
            raise ValueError(f"不支持的城镇操作: {action_type}")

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
                raise ValueError(f"【{current_node.node_name}】的整备已经结束，可以前往下一区域")
            if evt.event_type != EventType.REST:
                raise ValueError(f"当前位于【{current_node.node_name}】，非城镇整备节点")

            if action_type == "leave_town":
                evt.resolved = True
                evt.resolution_summary = "已完成营地整备，准备继续远征。"
                current_node.active_event = evt
                current_node.event_resolved = True
                new_version = world["version"] + 1
                payload = {
                    "action_type": "leave_town",
                    "summary": "结束整备，准备出发",
                    "remaining_services": max(
                        0, current_node.town_services_limit - current_node.town_services_used
                    ),
                }
                self.store.commit_turn(
                    version=new_version,
                    action_count=world["action_count"],
                    current_node_id=world["current_node_id"],
                    expected_version=world["version"],
                    nodes=[current_node],
                    events=[(new_version, "town_action", payload)],
                )
                return {"version": new_version, **payload}

            if current_node.town_services_used >= current_node.town_services_limit:
                raise ValueError("本城镇的整备次数已用尽，请结束整备继续前行")

            healed_hp = 0
            healed_mp = 0
            supplies_delta = 0
            stress_delta = 0
            cleared_status: str | None = None

            if action_type == "camp_rest":
                healed_hp = min(player.max_hp - player.hp, max(15, int(round(player.max_hp * 0.6))))
                healed_mp = min(player.max_mp - player.mp, max(10, int(round(player.max_mp * 0.6))))
                player.hp += healed_hp
                player.mp += healed_mp
                stress_before = player.stress
                player.stress = max(0, player.stress - 25)
                stress_delta = player.stress - stress_before
                cleared_status = self._cleanse_first_negative_status(player)
                summary = f"营地休整：+{healed_hp}HP +{healed_mp}MP，压力 {stress_delta}"
                if cleared_status:
                    summary += f"，清除「{cleared_status}」"

            elif action_type == "resupply":
                before_sup = player.supplies
                player.supplies = min(player.max_supplies, player.supplies + 4)
                supplies_delta = player.supplies - before_sup
                summary = f"补充远征补给：+{supplies_delta} 补给（当前 {player.supplies}/{player.max_supplies}）"

            elif action_type == "upgrade_skill":
                target_sid = skill_id or (player.skills[0].skill_id if player.skills else None)
                if not target_sid:
                    raise ValueError("当前没有可强化的技能")
                upgraded_name = self._upgrade_skill_in_place(player, target_sid)
                summary = f"营火磨砺战技：强化为「{upgraded_name}」（威力提升、MP 消耗降低）"

            else:  # calm_mind
                stress_before = player.stress
                player.stress = max(0, player.stress - 40)
                stress_delta = player.stress - stress_before
                healed_mp = min(player.max_mp - player.mp, max(8, int(round(player.max_mp * 0.3))))
                player.mp += healed_mp
                summary = f"静心整备：压力 {stress_delta}，+{healed_mp}MP"

            current_node.town_services_used += 1
            remaining = max(0, current_node.town_services_limit - current_node.town_services_used)
            if remaining == 0:
                evt.resolved = True
                evt.resolution_summary = summary
                current_node.active_event = evt
                current_node.event_resolved = True

            new_version = world["version"] + 1
            payload = {
                "action_type": action_type,
                "healed_hp": healed_hp,
                "healed_mp": healed_mp,
                "supplies_delta": supplies_delta,
                "stress_delta": stress_delta,
                "cleared_status": cleared_status,
                "remaining_services": remaining,
                "event_resolved": current_node.event_resolved,
                "hp": player.hp,
                "mp": player.mp,
                "stress": player.stress,
                "supplies": player.supplies,
                "summary": summary,
            }
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
                nodes=[current_node],
                events=[(new_version, "town_action", payload)],
            )
            return {"version": new_version, **payload}

    def buy_shop_offer(self, offer_id: str, player_id: str = "player_1") -> dict:
        """在行商补给站购买商品（零延迟确定性交易）"""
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
            if current_node.event_resolved or evt is None or evt.event_type != EventType.SHOP:
                raise ValueError("当前不在可交易的行商节点")
            offer = next((o for o in evt.shop_offers if o.offer_id == offer_id), None)
            if offer is None:
                raise ValueError("商品不存在")
            if offer.purchased:
                raise ValueError(f"「{offer.label}」已售罄")
            if player.gold < offer.price:
                raise ValueError(f"金币不足！需要 {offer.price} 金币，当前仅剩 {player.gold}")

            player.gold -= offer.price
            offer.purchased = True
            if offer.kind == "item" and offer.item is not None:
                player.inventory.pending_loot.append(offer.item.model_copy(deep=True))
                summary = f"花费 {offer.price} 金币购入「{offer.label}」（已放入战利品区）"
            elif offer.kind == "supply":
                before_sup = player.supplies
                player.supplies = min(player.max_supplies, player.supplies + 4)
                summary = f"花费 {offer.price} 金币购买补给包（+{player.supplies - before_sup} 补给）"
            elif offer.kind == "cleanse":
                cleared = self._cleanse_first_negative_status(player)
                before_s = player.stress
                player.stress = max(0, player.stress - 30)
                extra = f"，清除「{cleared}」" if cleared else ""
                summary = f"花费 {offer.price} 金币接受净化：压力 {player.stress - before_s}{extra}"
            else:
                summary = f"花费 {offer.price} 金币购入「{offer.label}」"

            current_node.active_event = evt
            new_version = world["version"] + 1
            payload = {"offer_id": offer_id, "price": offer.price, "gold": player.gold, "summary": summary}
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
                nodes=[current_node],
                events=[(new_version, "shop_buy", payload)],
            )
            return {"version": new_version, **payload}

    def leave_shop(self, player_id: str = "player_1") -> dict:
        """结束行商交易并解锁下一层移动"""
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
            if current_node.event_resolved or evt is None or evt.event_type != EventType.SHOP:
                raise ValueError("当前不在行商节点或交易已结束")
            evt.resolved = True
            evt.resolution_summary = "离开行商摊位，继续远征。"
            current_node.active_event = evt
            current_node.event_resolved = True
            new_version = world["version"] + 1
            payload = {"summary": "离开行商摊位，准备前往下一区域"}
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                nodes=[current_node],
                events=[(new_version, "shop_leave", payload)],
            )
            return {"version": new_version, **payload}

    def pick_treasure(self, item_id: str | None = None, player_id: str = "player_1") -> dict:
        """在遗物宝箱节点 3 选 1 拾取道具（或传 item_id=None 折换金币与补给）"""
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
            if current_node.event_resolved or evt is None or evt.event_type != EventType.TREASURE:
                raise ValueError("当前不在遗物宝箱节点或宝箱已开启")

            if item_id is None:
                player.gold += 45
                before_sup = player.supplies
                player.supplies = min(player.max_supplies, player.supplies + 2)
                summary = f"放弃遗物，回收了 +45 金币与 +{player.supplies - before_sup} 补给"
            else:
                chosen = next((i for i in evt.treasure_choices if i.item_id == item_id), None)
                if chosen is None:
                    raise ValueError("宝箱中不存在该遗物")
                player.inventory.pending_loot.append(chosen.model_copy(deep=True))
                summary = f"从遗物宝箱中选取了「{chosen.name}」（已放入战利品区）"

            evt.resolved = True
            evt.resolution_summary = summary
            current_node.active_event = evt
            current_node.event_resolved = True
            new_version = world["version"] + 1
            payload = {"item_id": item_id, "summary": summary, "gold": player.gold}
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
                nodes=[current_node],
                events=[(new_version, "treasure_pick", payload)],
            )
            return {"version": new_version, **payload}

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
        """自由属性检定原语：确定性风险裁定、状态衰减与单事务原子提交"""
        if attr_name not in VALID_ATTRS:
            raise ValueError(f"不支持的属性名: {attr_name}，可选: {', '.join(VALID_ATTRS)}")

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
            alive_before_turn = [e for e in node_enemies if e.is_alive or any(t.get("attacker_id") == e.entity_id for t in enemy_turns)]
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

            # 遭遇事件成功时按概率领悟新技能（大成功必得，普通成功 45% 概率）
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
        """确定性 NPC 对话原语：守住铁律——死人（已阵亡 NPC 或敌人）绝不可对话或复活"""
        with self._lock:
            world = self.store.get_world()
            player = self.store.get_entity(player_id)
            if world is None or player is None:
                raise ValueError("世界或玩家不存在")
            self._ensure_game_active(world, player)

            current_node = self.store.get_node(world["current_node_id"])
            if current_node is None:
                raise ValueError("当前节点不存在")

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
