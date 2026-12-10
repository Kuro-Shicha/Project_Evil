from collections.abc import Callable
import random
from typing import Any

from app.core.dice import CheckOutcome, roll_check
from app.core.item_generator import generate_items_via_llm
from app.core.models import (
    Attributes,
    Entity,
    InventoryGrid,
    Item,
    MapNode,
    NodeType,
    PlacedItem,
    StatusEffect,
)
from app.core.world_loader import load_world_template
from app.database.store import GameStore


VALID_ATTRS = ("strength", "dexterity", "intelligence", "fortune", "will", "tolerance")

# 不同风险等级在自由检定失败时的确定性代价
RISK_HP_PENALTY = {
    "low": {"failure": 0, "critical_failure": 5},
    "medium": {"failure": 8, "critical_failure": 15},
    "high": {"failure": 15, "critical_failure": 25},
}


class GameService:
    def __init__(self, store: GameStore, llm_provider: Callable[[], Any] | None = None):
        self.store = store
        self.llm_provider = llm_provider

    def init_world(
        self,
        world_id: str = "dark_forest",
        player_name: str = "无名旅者",
        allocation: dict[str, int] | None = None,
    ) -> dict:
        """从世界观 JSON 剧本插件初始化全新一局游戏（支持玩家自定义 60 点建卡）"""
        tpl = load_world_template(world_id)
        alloc = allocation or {
            "strength": 15,
            "dexterity": 15,
            "intelligence": 10,
            "fortune": 10,
            "will": 5,
            "tolerance": 5,
        }
        attrs = Attributes.from_player_allocation(**alloc)
        max_hp = 60 + attrs.tolerance
        max_mp = 20 + attrs.intelligence // 2

        # 开局保持空背包，所有道具均由 LLM 在探索/战斗中动态生成并存入数据库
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
            inventory=InventoryGrid(cols=6, rows=5, items=[], pending_loot=[]),
        )

        self.store.reset()
        for node in tpl.nodes:
            is_start = node.node_id == tpl.start_node_id
            # 城镇节点无需强制锁定；事件与战斗节点首次进入后必须解决才能离开
            resolved = node.node_type == NodeType.TOWN
            node_copy = node.model_copy(
                update={"visited": is_start, "event_resolved": resolved}
            )
            self.store.save_node(node_copy)
        for enemy in tpl.enemies:
            self.store.save_entity(enemy)
        self.store.save_entity(player)
        self.store.save_world(
            version=0,
            action_count=0,
            current_node_id=tpl.start_node_id,
            meta={
                "world_id": tpl.world_id,
                "title": tpl.title,
                "genre": tpl.genre,
                "background_prompt": tpl.background_prompt,
                "goal": tpl.goal,
            },
        )
        return self.get_snapshot()

    def init_demo_world(self) -> dict:
        return self.init_world(world_id="dark_forest")

    def _get_move_lock_reason(
        self, current_node: MapNode, all_entities: dict[str, Entity]
    ) -> str | None:
        """检查当前节点是否因未完成事件或战斗而禁止移动"""
        if current_node.node_type == NodeType.EVENT and not current_node.event_resolved:
            return f"【{current_node.node_name}】的遭遇事件尚未解决，必须先应对当前事件才能离开"
        if current_node.node_type == NodeType.COMBAT:
            alive_enemies = [
                all_entities[eid].name
                for eid in current_node.enemy_ids
                if eid in all_entities and all_entities[eid].is_alive
            ]
            if alive_enemies:
                return f"【{current_node.node_name}】的战斗尚未结束（存活敌人：{'、'.join(alive_enemies)}），击败前无法离开"
        return None

    def get_snapshot(self) -> dict:
        # 从数据库读取最新权威状态（F5 刷新恢复）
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
                        }
                    )
            for eid in current_node.enemy_ids:
                if eid in all_entities:
                    node_enemies.append(_serialize_entity(all_entities[eid]))

        all_nodes_summary = [
            {
                "node_id": n.node_id,
                "node_name": n.node_name,
                "node_type": n.node_type.value,
                "difficulty": n.difficulty,
                "neighbor_nodes": n.neighbor_nodes,
                "visited": n.visited,
                "event_resolved": n.event_resolved,
            }
            for n in all_nodes.values()
        ]

        return {
            "world": {
                "version": world["version"],
                "action_count": world["action_count"],
                "current_node_id": world["current_node_id"],
            },
            "world_meta": world.get("meta") or {},
            "current_node": current_node.model_dump(mode="json") if current_node else None,
            "can_move": move_lock_reason is None,
            "move_lock_reason": move_lock_reason,
            "neighbors": neighbor_info,
            "all_nodes": all_nodes_summary,
            "node_enemies": node_enemies,
            "player": _serialize_entity(all_entities["player_1"]) if "player_1" in all_entities else None,
        }

    def move_to(self, target_node_id: str, player_id: str = "player_1") -> dict:
        world = self.store.get_world()
        if world is None:
            raise RuntimeError("世界尚未初始化")

        current_node = self.store.get_node(world["current_node_id"])
        target_node = self.store.get_node(target_node_id)
        player = self.store.get_entity(player_id)

        if current_node is None or target_node is None or player is None:
            raise ValueError("节点或玩家不存在")
        if not player.is_alive:
            raise ValueError(f"{player.name}已死亡，无法移动")

        # 1. 检查当前节点的强制事件/战斗是否已结束（未结束禁止离开）
        all_entities = {e.entity_id: e for e in self.store.list_entities()}
        lock_reason = self._get_move_lock_reason(current_node, all_entities)
        if lock_reason is not None:
            raise ValueError(lock_reason)

        # 2. 检查目标节点是否与当前节点相连
        if target_node_id not in current_node.neighbor_nodes:
            raise ValueError(f"无法从【{current_node.node_name}】直接前往【{target_node.node_name}】")

        # 3. 仅首次探索未访问的新节点才计入 action_count，防止在老路反复横跳刷奖励骰子
        is_first_visit = not target_node.visited
        target_node.visited = True
        new_action_count = world["action_count"] + (1 if is_first_visit else 0)
        new_version = world["version"] + 1

        self.store.save_node(target_node)
        self.store.save_world(
            version=new_version,
            action_count=new_action_count,
            current_node_id=target_node.node_id,
        )
        self.store.append_event(
            version=new_version,
            event_type="move",
            payload={
                "from": current_node.node_id,
                "to": target_node.node_id,
                "to_type": target_node.node_type.value,
                "is_first_visit": is_first_visit,
                "action_count": new_action_count,
            },
        )

        # 仅当本次是新节点探索且累计达到 5 的倍数时，才触发运气判定掉落额外骰子
        bonus_dice_event = None
        if is_first_visit and new_action_count > 0 and new_action_count % 5 == 0:
            fortune = player.get_effective_attributes().fortune
            luck_result = roll_check(
                fortune,
                extra_dice=player.extra_dice,
                difficulty=target_node.difficulty,
            )
            outcome = luck_result["outcome"]
            gained_die = None
            if outcome == CheckOutcome.CRITICAL_SUCCESS:
                gained_die = 8
            elif outcome in (CheckOutcome.SUCCESS, CheckOutcome.HARD_SUCCESS):
                gained_die = 6

            if gained_die is not None:
                if len(player.extra_dice) < 5:
                    player.extra_dice.append(gained_die)
                else:
                    min_idx = player.extra_dice.index(min(player.extra_dice))
                    if gained_die > player.extra_dice[min_idx]:
                        player.extra_dice[min_idx] = gained_die
                self.store.save_entity(player)

            new_version += 1
            self.store.save_world(
                version=new_version,
                action_count=new_action_count,
                current_node_id=target_node.node_id,
            )
            bonus_dice_event = {
                "luck_outcome": outcome.value,
                "luck_roll": {**luck_result, "attr_name": "fortune", "outcome": outcome.value},
                "gained_die": gained_die,
                "extra_dice": player.extra_dice,
            }
            self.store.append_event(
                version=new_version,
                event_type="fortune_dice_reward",
                payload=bonus_dice_event,
            )

        return {
            "version": new_version,
            "action_count": new_action_count,
            "current_node": target_node.model_dump(mode="json"),
            "bonus_dice_event": bonus_dice_event,
        }

    def town_rest(self, player_id: str = "player_1") -> dict:
        """城镇专属原子动作：休整回满血蓝并清除负面异常状态"""
        world = self.store.get_world()
        if world is None:
            raise RuntimeError("世界尚未初始化")

        current_node = self.store.get_node(world["current_node_id"])
        player = self.store.get_entity(player_id)
        if current_node is None or player is None:
            raise ValueError("节点或玩家不存在")
        if not player.is_alive:
            raise ValueError(f"{player.name}已死亡，无法休整")
        if current_node.node_type != NodeType.TOWN:
            raise ValueError(f"当前位于【{current_node.node_name}】（{current_node.node_type.value}节点），只有在城镇节点才能休整")

        healed_hp = player.max_hp - player.hp
        healed_mp = player.max_mp - player.mp
        cleared_effects = [e.name for e in player.status_effects]

        player.hp = player.max_hp
        player.mp = player.max_mp
        player.status_effects = []

        new_version = world["version"] + 1
        self.store.save_entity(player)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )
        payload = {
            "player_id": player.entity_id,
            "healed_hp": healed_hp,
            "healed_mp": healed_mp,
            "cleared_effects": cleared_effects,
            "hp": player.hp,
            "mp": player.mp,
        }
        self.store.append_event(version=new_version, event_type="town_rest", payload=payload)
        return {"version": new_version, **payload}

    def attribute_check(
        self,
        attr_name: str,
        risk_level: str = "medium",
        player_id: str = "player_1",
        intent_summary: str = "",
    ) -> dict:
        """万能自由检定原语：接住玩家在任意场景下的自由创意行动"""
        if attr_name not in VALID_ATTRS:
            raise ValueError(f"不支持的属性名: {attr_name}，可选: {VALID_ATTRS}")
        if risk_level not in RISK_HP_PENALTY:
            risk_level = "medium"

        world = self.store.get_world()
        if world is None:
            raise RuntimeError("世界尚未初始化")
        current_node = self.store.get_node(world["current_node_id"])
        player = self.store.get_entity(player_id)
        if current_node is None or player is None:
            raise ValueError("节点或玩家不存在")
        if not player.is_alive:
            raise ValueError(f"{player.name}已死亡，无法行动")

        # 事件节点有且仅会强制触发一次事件，已结束后不可重复刷检定
        if current_node.node_type == NodeType.EVENT and current_node.event_resolved:
            raise ValueError(f"【{current_node.node_name}】的事件已经结束，不会重复触发，请前往其他区域")

        effective_attrs = player.get_effective_attributes()
        attr_value = getattr(effective_attrs, attr_name)
        roll_res = roll_check(
            attr_value,
            extra_dice=player.extra_dice,
            difficulty=current_node.difficulty,
        )
        outcome = roll_res["outcome"]

        hp_delta = 0
        added_status = None
        if outcome == CheckOutcome.CRITICAL_SUCCESS:
            # 大成功：振奋恢复少量体力
            hp_delta = min(5, player.max_hp - player.hp)
            player.hp += hp_delta
        elif outcome == CheckOutcome.FAILURE:
            loss = RISK_HP_PENALTY[risk_level]["failure"]
            hp_delta = -loss
            player.hp = max(0, player.hp - loss)
        elif outcome == CheckOutcome.CRITICAL_FAILURE:
            loss = RISK_HP_PENALTY[risk_level]["critical_failure"]
            hp_delta = -loss
            player.hp = max(0, player.hp - loss)
            if risk_level == "high":
                effect = StatusEffect(name="轻伤", modifier={attr_name: -10}, duration=3)
                player.status_effects.append(effect)
                added_status = effect.name

        if player.hp == 0:
            player.is_alive = False

        # 在事件节点完成本次判定后，标记事件已结束，解锁移动；成功时由 LLM 动态生成道具并落库
        dropped_loot: list[dict] = []
        if current_node.node_type == NodeType.EVENT and not current_node.event_resolved:
            current_node.event_resolved = True
            self.store.save_node(current_node)
            loot_count = 0
            if outcome == CheckOutcome.CRITICAL_SUCCESS:
                loot_count = 2
            elif outcome in (CheckOutcome.SUCCESS, CheckOutcome.HARD_SUCCESS):
                loot_count = 1

            if loot_count > 0:
                context_desc = (
                    f"玩家在【{current_node.node_name}】({current_node.description})中"
                    f"执行了「{intent_summary or attr_name + '检定'}」，结果：{outcome.value}"
                )
                new_items = self._generate_and_persist_loot(
                    world=world,
                    fortune_value=effective_attrs.fortune,
                    count=loot_count,
                    context=context_desc,
                )
                player.inventory.pending_loot.extend(new_items)
                dropped_loot = [i.model_dump(mode="json") for i in new_items]

        new_version = world["version"] + 1
        self.store.save_entity(player)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )

        payload = {
            "player_id": player.entity_id,
            "node_id": current_node.node_id,
            "node_type": current_node.node_type.value,
            "attr_name": attr_name,
            "risk_level": risk_level,
            "intent_summary": intent_summary,
            "roll_result": {**roll_res, "attr_name": attr_name, "outcome": outcome.value},
            "hp_delta": hp_delta,
            "added_status": added_status,
            "dropped_loot": dropped_loot,
            "player_hp": player.hp,
            "player_is_alive": player.is_alive,
        }
        self.store.append_event(version=new_version, event_type="attribute_check", payload=payload)
        return {"version": new_version, **payload}

    def attack(
        self,
        attacker_id: str,
        defender_id: str,
        attr_name: str = "strength",
    ) -> dict:
        """战斗节点专属动作：支持用力量平砍、智力法术、敏捷偷袭等不同属性进攻"""
        if attr_name not in VALID_ATTRS:
            attr_name = "strength"

        world = self.store.get_world()
        if world is None:
            raise RuntimeError("世界尚未初始化")

        current_node = self.store.get_node(world["current_node_id"])
        attacker = self.store.get_entity(attacker_id)
        defender = self.store.get_entity(defender_id)

        if attacker is None or defender is None or current_node is None:
            raise ValueError("攻击者、目标或当前节点不存在")

        # 强校验：只能在战斗节点攻击当前节点里的敌人
        if current_node.node_type != NodeType.COMBAT:
            raise ValueError(f"当前位于【{current_node.node_name}】（非战斗节点），这里没有可攻击的敌人")
        if defender.entity_id not in current_node.enemy_ids:
            raise ValueError(f"{defender.name}不在当前节点【{current_node.node_name}】中，无法攻击")

        # 判断双方是否存活（守住不变量 1：死人不可再被交互/攻击）
        if not attacker.is_alive:
            raise ValueError(f"{attacker.name}已死亡，无法攻击")
        if not defender.is_alive:
            raise ValueError(f"{defender.name}已死亡，无法再次攻击")

        atk_stat = getattr(attacker.get_effective_attributes(), attr_name)
        tolerance = defender.get_effective_attributes().tolerance
        attack_result = roll_check(
            atk_stat,
            extra_dice=attacker.extra_dice,
            difficulty=current_node.difficulty,
        )
        outcome = attack_result["outcome"]

        base_damage = max(8, atk_stat // 2 - tolerance // 4)
        damage = 0
        backlash_damage = 0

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

        new_version = world["version"] + 1
        self.store.save_entity(attacker)
        self.store.save_entity(defender)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )

        serializable_roll = {**attack_result, "attr_name": attr_name, "outcome": outcome.value}
        event_payload = {
            "attacker_id": attacker.entity_id,
            "defender_id": defender.entity_id,
            "defender_name": defender.name,
            "attr_name": attr_name,
            "attack_result": serializable_roll,
            "damage": damage,
            "backlash_damage": backlash_damage,
            "attacker_hp": attacker.hp,
            "defender_hp": defender.hp,
            "defender_is_alive": defender.is_alive,
        }
        self.store.append_event(version=new_version, event_type="attack", payload=event_payload)

        if not defender.is_alive:
            # 击杀敌人由 LLM 动态生成 2 件贴合当前世界观的战利品并存入数据库
            if attacker.is_player:
                fortune_val = attacker.get_effective_attributes().fortune
                context_desc = (
                    f"玩家在【{current_node.node_name}】击败了敌人「{defender.name}」"
                )
                loot_items = self._generate_and_persist_loot(
                    world=world,
                    fortune_value=fortune_val,
                    count=2,
                    context=context_desc,
                )
                attacker.inventory.pending_loot.extend(loot_items)
                self.store.save_entity(attacker)

            # 检查当前战斗节点是否已击败全部敌人，全部击败则解锁移动
            all_entities = {e.entity_id: e for e in self.store.list_entities()}
            all_dead = all(
                (eid not in all_entities) or (not all_entities[eid].is_alive)
                for eid in current_node.enemy_ids
            )
            if all_dead and not current_node.event_resolved:
                current_node.event_resolved = True
                self.store.save_node(current_node)

            new_version += 1
            self.store.save_world(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
            )
            self.store.append_event(
                version=new_version,
                event_type="entity_died",
                payload={"entity_id": defender.entity_id, "killed_by": attacker.entity_id},
            )

        return {"version": new_version, **event_payload}

    # ==================== 二维格子物品栏 ====================

    def _roll_loot_items(self, fortune_value: int, count: int = 1) -> list[Item]:
        """根据运气值调整普通/稀有/史诗品质权重，随机抽取掉落道具"""
        epic_weight = min(35, max(5, fortune_value - 25))
        rare_weight = min(45, max(20, fortune_value // 2 + 10))
        common_weight = max(20, 100 - epic_weight - rare_weight)

        by_rarity = {
            "common": [x for x in LOOT_POOL if x["rarity"] == "common"],
            "rare": [x for x in LOOT_POOL if x["rarity"] == "rare"],
            "epic": [x for x in LOOT_POOL if x["rarity"] == "epic"],
        }

        result: list[Item] = []
        for _ in range(count):
            rarity = random.choices(
                ["common", "rare", "epic"],
                weights=[common_weight, rare_weight, epic_weight],
                k=1,
            )[0]
            tpl = random.choice(by_rarity[rarity])
            result.append(Item(item_id=f"item_{uuid.uuid4().hex[:8]}", **tpl))
        return result

    @staticmethod
    def _can_place_item(
        inv: InventoryGrid,
        x: int,
        y: int,
        w: int,
        h: int,
        ignore_item_id: str | None = None,
    ) -> bool:
        """确定性 AABB 碰撞与越界检测"""
        if x < 0 or y < 0 or x + w > inv.cols or y + h > inv.rows:
            return False
        for placed in inv.items:
            if ignore_item_id and placed.item.item_id == ignore_item_id:
                continue
            pw = placed.effective_width
            ph = placed.effective_height
            overlap = not (
                x + w <= placed.x
                or placed.x + pw <= x
                or y + h <= placed.y
                or placed.y + ph <= y
            )
            if overlap:
                return False
        return True

    def loot_place_item(
        self,
        item_id: str,
        x: int,
        y: int,
        rotated: bool = False,
        player_id: str = "player_1",
    ) -> dict:
        """将待拾取弹窗中的道具拖入背包指定格子"""
        world = self.store.get_world()
        player = self.store.get_entity(player_id)
        if world is None or player is None:
            raise ValueError("世界或玩家不存在")

        target_item = next(
            (i for i in player.inventory.pending_loot if i.item_id == item_id), None
        )
        if target_item is None:
            raise ValueError("待拾取战利品中不存在该道具")

        w = target_item.height if rotated else target_item.width
        h = target_item.width if rotated else target_item.height
        if not self._can_place_item(player.inventory, x, y, w, h):
            raise ValueError(f"无法将【{target_item.name}】({w}×{h}) 放置到 ({x}, {y})：超出边界或与其他物品重叠")

        player.inventory.pending_loot = [
            i for i in player.inventory.pending_loot if i.item_id != item_id
        ]
        player.inventory.items.append(
            PlacedItem(item=target_item, x=x, y=y, rotated=rotated)
        )

        new_version = world["version"] + 1
        self.store.save_entity(player)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )
        self.store.append_event(
            version=new_version,
            event_type="item_looted",
            payload={"item_id": item_id, "name": target_item.name, "x": x, "y": y, "rotated": rotated},
        )
        return self.get_snapshot()

    def move_inventory_item(
        self,
        item_id: str,
        x: int,
        y: int,
        rotated: bool = False,
        player_id: str = "player_1",
    ) -> dict:
        """在物品栏格子内拖拽移动或旋转已有物品"""
        world = self.store.get_world()
        player = self.store.get_entity(player_id)
        if world is None or player is None:
            raise ValueError("世界或玩家不存在")

        placed = next(
            (p for p in player.inventory.items if p.item.item_id == item_id), None
        )
        if placed is None:
            raise ValueError("物品栏中不存在该物品")

        w = placed.item.height if rotated else placed.item.width
        h = placed.item.width if rotated else placed.item.height
        if not self._can_place_item(player.inventory, x, y, w, h, ignore_item_id=item_id):
            raise ValueError(f"无法移动到 ({x}, {y})：空间不足或与其他物品重叠")

        placed.x = x
        placed.y = y
        placed.rotated = rotated

        new_version = world["version"] + 1
        self.store.save_entity(player)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )
        return self.get_snapshot()

    def delete_inventory_item(self, item_id: str, player_id: str = "player_1") -> dict:
        """删除/丢弃物品栏中的某个物品"""
        world = self.store.get_world()
        player = self.store.get_entity(player_id)
        if world is None or player is None:
            raise ValueError("世界或玩家不存在")

        removed = next(
            (p for p in player.inventory.items if p.item.item_id == item_id), None
        )
        if removed is None:
            raise ValueError("物品栏中不存在该物品")

        player.inventory.items = [
            p for p in player.inventory.items if p.item.item_id != item_id
        ]
        new_version = world["version"] + 1
        self.store.save_entity(player)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )
        self.store.append_event(
            version=new_version,
            event_type="item_deleted",
            payload={"item_id": item_id, "name": removed.item.name},
        )
        return self.get_snapshot()

    def discard_pending_loot(
        self, item_id: str | None = None, player_id: str = "player_1"
    ) -> dict:
        """丢弃单个或全部待拾取战利品"""
        world = self.store.get_world()
        player = self.store.get_entity(player_id)
        if world is None or player is None:
            raise ValueError("世界或玩家不存在")

        if item_id is None:
            player.inventory.pending_loot = []
        else:
            player.inventory.pending_loot = [
                i for i in player.inventory.pending_loot if i.item_id != item_id
            ]

        new_version = world["version"] + 1
        self.store.save_entity(player)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )
        return self.get_snapshot()

    # ==================== 塔科夫式二维格子物品栏 ====================

    def _roll_rarities(self, fortune_value: int, count: int = 1) -> list[str]:
        """品质仍由后端按运气确定性掷骰决定，LLM 只负责在指定品质下设计创意道具"""
        epic_weight = min(35, max(5, fortune_value - 25))
        rare_weight = min(45, max(20, fortune_value // 2 + 10))
        common_weight = max(20, 100 - epic_weight - rare_weight)
        return random.choices(
            ["common", "rare", "epic"],
            weights=[common_weight, rare_weight, epic_weight],
            k=count,
        )

    def _generate_and_persist_loot(
        self,
        world: dict[str, Any],
        fortune_value: int,
        count: int,
        context: str,
    ) -> list[Item]:
        """调用当前激活的 LLM 动态生成道具，经确定性边界校验后存入 item_catalog 表"""
        if self.llm_provider is None:
            return []

        rarities = self._roll_rarities(fortune_value, count=count)
        world_meta = world.get("meta") or {}
        world_id = world_meta.get("world_id", "default")

        llm = self.llm_provider()
        items = generate_items_via_llm(
            llm=llm,
            world_meta=world_meta,
            context=context,
            rarities=rarities,
        )
        for item in items:
            self.store.save_catalog_item(world_id, item.model_dump(mode="json"))
        return items

    @staticmethod
    def _can_place_item(
        inv: InventoryGrid,
        x: int,
        y: int,
        w: int,
        h: int,
        ignore_item_id: str | None = None,
    ) -> bool:
        """确定性 AABB 碰撞与越界检测"""
        if x < 0 or y < 0 or x + w > inv.cols or y + h > inv.rows:
            return False
        for placed in inv.items:
            if ignore_item_id and placed.item.item_id == ignore_item_id:
                continue
            pw = placed.effective_width
            ph = placed.effective_height
            overlap = not (
                x + w <= placed.x
                or placed.x + pw <= x
                or y + h <= placed.y
                or placed.y + ph <= y
            )
            if overlap:
                return False
        return True

    def loot_place_item(
        self,
        item_id: str,
        x: int,
        y: int,
        rotated: bool = False,
        player_id: str = "player_1",
    ) -> dict:
        """将待拾取弹窗中的道具拖入背包指定格子"""
        world = self.store.get_world()
        player = self.store.get_entity(player_id)
        if world is None or player is None:
            raise ValueError("世界或玩家不存在")

        target_item = next(
            (i for i in player.inventory.pending_loot if i.item_id == item_id), None
        )
        if target_item is None:
            raise ValueError("待拾取战利品中不存在该道具")

        w = target_item.height if rotated else target_item.width
        h = target_item.width if rotated else target_item.height
        if not self._can_place_item(player.inventory, x, y, w, h):
            raise ValueError(f"无法将【{target_item.name}】({w}×{h}) 放置到 ({x}, {y})：超出边界或与其他物品重叠")

        player.inventory.pending_loot = [
            i for i in player.inventory.pending_loot if i.item_id != item_id
        ]
        player.inventory.items.append(
            PlacedItem(item=target_item, x=x, y=y, rotated=rotated)
        )

        new_version = world["version"] + 1
        self.store.save_entity(player)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )
        self.store.append_event(
            version=new_version,
            event_type="item_looted",
            payload={"item_id": item_id, "name": target_item.name, "x": x, "y": y, "rotated": rotated},
        )
        return self.get_snapshot()

    def move_inventory_item(
        self,
        item_id: str,
        x: int,
        y: int,
        rotated: bool = False,
        player_id: str = "player_1",
    ) -> dict:
        """在物品栏格子内拖拽移动或旋转已有物品"""
        world = self.store.get_world()
        player = self.store.get_entity(player_id)
        if world is None or player is None:
            raise ValueError("世界或玩家不存在")

        placed = next(
            (p for p in player.inventory.items if p.item.item_id == item_id), None
        )
        if placed is None:
            raise ValueError("物品栏中不存在该物品")

        w = placed.item.height if rotated else placed.item.width
        h = placed.item.width if rotated else placed.item.height
        if not self._can_place_item(player.inventory, x, y, w, h, ignore_item_id=item_id):
            raise ValueError(f"无法移动到 ({x}, {y})：空间不足或与其他物品重叠")

        placed.x = x
        placed.y = y
        placed.rotated = rotated

        new_version = world["version"] + 1
        self.store.save_entity(player)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )
        return self.get_snapshot()

    def delete_inventory_item(self, item_id: str, player_id: str = "player_1") -> dict:
        """删除/丢弃物品栏中的某个物品"""
        world = self.store.get_world()
        player = self.store.get_entity(player_id)
        if world is None or player is None:
            raise ValueError("世界或玩家不存在")

        removed = next(
            (p for p in player.inventory.items if p.item.item_id == item_id), None
        )
        if removed is None:
            raise ValueError("物品栏中不存在该物品")

        player.inventory.items = [
            p for p in player.inventory.items if p.item.item_id != item_id
        ]
        new_version = world["version"] + 1
        self.store.save_entity(player)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )
        self.store.append_event(
            version=new_version,
            event_type="item_deleted",
            payload={"item_id": item_id, "name": removed.item.name},
        )
        return self.get_snapshot()

    def discard_pending_loot(
        self, item_id: str | None = None, player_id: str = "player_1"
    ) -> dict:
        """丢弃单个或全部待拾取战利品"""
        world = self.store.get_world()
        player = self.store.get_entity(player_id)
        if world is None or player is None:
            raise ValueError("世界或玩家不存在")

        if item_id is None:
            player.inventory.pending_loot = []
        else:
            player.inventory.pending_loot = [
                i for i in player.inventory.pending_loot if i.item_id != item_id
            ]

        new_version = world["version"] + 1
        self.store.save_entity(player)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )
        return self.get_snapshot()
