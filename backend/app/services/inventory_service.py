import random
from typing import Any

from app.core.item_generator import generate_items_via_llm
from app.core.models import Entity, EventType, InventoryGrid, Item, MapNode, PlacedItem


class InventoryMixin:
    """二维格子背包、战利品生成、道具使用与钥匙开锁模块"""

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

    def _generate_loot_items_only(
        self,
        world_meta: dict[str, Any],
        fortune_value: int,
        count: int,
        context: str,
    ) -> tuple[list[Item], str | None]:
        """无副作用地调用 LLM 生成战利品列表（不写库、不改状态），供后台预生成与并发结算复用"""
        if self.llm_provider is None or count <= 0:
            return [], None
        try:
            rarities = self._roll_rarities(fortune_value, count=count)
            llm = self.llm_provider()
            items = generate_items_via_llm(
                llm=llm,
                world_meta=world_meta,
                context=context,
                rarities=rarities,
            )
            return items, None
        except Exception as err:
            return [], f"战利品生成失败（已安全跳过）：{err}"

    def _persist_loot_items(self, world_id: str, items: list[Item]) -> None:
        """将确认发放给玩家的战利品持久化到 item_catalog 表"""
        for item in items:
            self.store.save_catalog_item(world_id, item.model_dump(mode="json"))

    def _safe_generate_loot(
        self,
        world: dict[str, Any],
        fortune_value: int,
        count: int,
        context: str,
    ) -> tuple[list[Item], str | None]:
        """容错调用 LLM 生成战利品并持久化：失败时安全降级为空列表，不阻断核心确定性事务"""
        world_meta = world.get("meta") or {}
        world_id = world_meta.get("world_id", "default")
        items, err = self._generate_loot_items_only(
            world_meta=world_meta,
            fortune_value=fortune_value,
            count=count,
            context=context,
        )
        if items:
            self._persist_loot_items(world_id, items)
        return items, err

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
        self._persist_loot_items(world_id, items)
        return items

    @staticmethod
    def _can_place_cells(
        inv: InventoryGrid,
        x: int,
        y: int,
        cells: list[tuple[int, int]],
        ignore_item_id: str | None = None,
    ) -> bool:
        """确定性逐格多格形状碰撞与越界检测（允许不规则物品在空缺凹槽处互相嵌合）"""
        if not cells:
            return False
        occupied: set[tuple[int, int]] = set()
        for placed in inv.items:
            if ignore_item_id and placed.item.item_id == ignore_item_id:
                continue
            occupied.update(placed.get_occupied_cells())

        for dx, dy in cells:
            gx, gy = x + dx, y + dy
            if gx < 0 or gy < 0 or gx >= inv.cols or gy >= inv.rows:
                return False
            if (gx, gy) in occupied:
                return False
        return True

    def loot_place_item(
        self,
        item_id: str,
        x: int,
        y: int,
        rotated: bool = False,
        rotation: int | None = None,
        player_id: str = "player_1",
    ) -> dict:
        """将待拾取弹窗中的异形道具拖入背包指定格子"""
        with self._lock:
            world = self.store.get_world()
            player = self.store.get_entity(player_id)
            if world is None or player is None:
                raise ValueError("世界或玩家不存在")

            target_item = next(
                (i for i in player.inventory.pending_loot if i.item_id == item_id), None
            )
            if target_item is None:
                raise ValueError("待拾取战利品中不存在该道具")

            rot = (rotation % 4) if rotation is not None else (1 if rotated else 0)
            cells = target_item.get_cells(rot)
            if not self._can_place_cells(player.inventory, x, y, cells):
                raise ValueError(
                    f"无法将【{target_item.name}】放置到 ({x}, {y})：超出边界或与其他物品重叠"
                )

            player.inventory.pending_loot = [
                i for i in player.inventory.pending_loot if i.item_id != item_id
            ]
            player.inventory.items.append(
                PlacedItem(
                    item=target_item,
                    x=x,
                    y=y,
                    rotated=(rot % 2 == 1),
                    rotation=rot,
                )
            )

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
                        "item_looted",
                        {
                            "item_id": item_id,
                            "name": target_item.name,
                            "x": x,
                            "y": y,
                            "rotated": rot % 2 == 1,
                            "rotation": rot,
                        },
                    )
                ],
            )
            return self.get_snapshot()

    def move_inventory_item(
        self,
        item_id: str,
        x: int,
        y: int,
        rotated: bool = False,
        rotation: int | None = None,
        player_id: str = "player_1",
    ) -> dict:
        """在物品栏格子内拖拽移动或 90° 四向旋转已有异形物品"""
        with self._lock:
            world = self.store.get_world()
            player = self.store.get_entity(player_id)
            if world is None or player is None:
                raise ValueError("世界或玩家不存在")

            placed = next(
                (p for p in player.inventory.items if p.item.item_id == item_id), None
            )
            if placed is None:
                raise ValueError("物品栏中不存在该物品")

            rot = (rotation % 4) if rotation is not None else (1 if rotated else 0)
            cells = placed.item.get_cells(rot)
            if not self._can_place_cells(player.inventory, x, y, cells, ignore_item_id=item_id):
                raise ValueError(f"无法移动到 ({x}, {y})：空间不足或与其他物品重叠")

            placed.x = x
            placed.y = y
            placed.rotation = rot
            placed.rotated = rot % 2 == 1

            new_version = world["version"] + 1
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
            )
            return self.get_snapshot()

    def sort_inventory(self, player_id: str = "player_1") -> dict:
        """一键整理：按占格数降序 + first-fit 装箱（优先保持当前朝向，必要时尝试四向旋转）"""
        with self._lock:
            world = self.store.get_world()
            player = self.store.get_entity(player_id)
            if world is None or player is None:
                raise ValueError("世界或玩家不存在")

            inv = player.inventory
            if len(inv.items) <= 1:
                return self.get_snapshot()

            ordered = sorted(
                inv.items,
                key=lambda p: (-len(p.item.get_cells()), p.item.item_id),
            )

            occupied: set[tuple[int, int]] = set()
            packed: list[tuple[PlacedItem, int, int, int]] = []
            for placed in ordered:
                rotations = [placed.rotation] + [r for r in range(4) if r != placed.rotation]
                spot: tuple[int, int, int, list[tuple[int, int]]] | None = None
                for rot in rotations:
                    cells = placed.item.get_cells(rot)
                    w = max(dx for dx, _ in cells) + 1
                    h = max(dy for _, dy in cells) + 1
                    for y in range(inv.rows - h + 1):
                        for x in range(inv.cols - w + 1):
                            absolute = [(x + dx, y + dy) for dx, dy in cells]
                            if all(c not in occupied for c in absolute):
                                spot = (x, y, rot, absolute)
                                break
                        if spot:
                            break
                    if spot:
                        break
                if spot is None:
                    # 贪心装箱对异形物品不保证成功：原布局本身是可行解，保持不变
                    return self.get_snapshot()
                x, y, rot, absolute = spot
                occupied.update(absolute)
                packed.append((placed, x, y, rot))

            for placed, x, y, rot in packed:
                placed.x = x
                placed.y = y
                placed.rotation = rot
                placed.rotated = rot % 2 == 1

            new_version = world["version"] + 1
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
                events=[(new_version, "inventory_sorted", {"count": len(packed)})],
            )
            return self.get_snapshot()

    def delete_inventory_item(self, item_id: str, player_id: str = "player_1") -> dict:
        """删除/丢弃物品栏中的某个物品"""
        with self._lock:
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
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
                events=[
                    (
                        new_version,
                        "item_deleted",
                        {"item_id": item_id, "name": removed.item.name},
                    )
                ],
            )
            return self.get_snapshot()

    def discard_pending_loot(
        self, item_id: str | None = None, player_id: str = "player_1"
    ) -> dict:
        """丢弃单个或全部待拾取战利品"""
        with self._lock:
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
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
            )
            return self.get_snapshot()

    def use_item(self, item_ref: str, player_id: str = "player_1") -> dict:
        """确定性使用背包中的消耗品或钥匙道具（支持按 item_id 或道具名匹配）"""
        with self._lock:
            world = self.store.get_world()
            player = self.store.get_entity(player_id)
            if world is None or player is None:
                raise ValueError("世界或玩家不存在")
            self._ensure_game_active(world, player)

            placed = next(
                (
                    p
                    for p in player.inventory.items
                    if p.item.item_id == item_ref or p.item.name == item_ref
                ),
                None,
            )
            if placed is None:
                raise ValueError(f"背包中不存在道具「{item_ref}」，无法使用")

            current_node = self.store.get_node(world["current_node_id"])
            evt = current_node.active_event if current_node else None
            in_combat = bool(
                current_node is not None
                and evt is not None
                and evt.event_type == EventType.COMBAT
                and not current_node.event_resolved
            )

            item = placed.item
            if item.item_type == "key" or item.key_tag:
                if in_combat:
                    raise ValueError("战斗进行中无法使用钥匙开锁，请先结束当前战斗")
                return self.unlock_target(
                    target_node_id=None,
                    key_item_id=item.item_id,
                    player_id=player_id,
                )

            if item.item_type != "consumable" and item.heal_hp <= 0 and item.heal_mp <= 0:
                raise ValueError(f"【{item.name}】是常驻装备道具，放在背包中即自动生效，无需主动消耗使用")

            # 战斗中消耗品作为「每回合限 1 次的快速动作」（不结束回合、不触发敌人反击，杜绝无限嗑药）
            if in_combat and player.combat_item_used_this_turn:
                raise ValueError("本回合已使用过 1 次快速道具，请先执行主行动（攻击 / 技能 / 防守架势）")

            healed_hp = min(item.heal_hp, max(0, player.max_hp - player.hp))
            healed_mp = min(item.heal_mp, max(0, player.max_mp - player.mp))
            player.hp += healed_hp
            player.mp += healed_mp
            player.inventory.items = [
                p for p in player.inventory.items if p.item.item_id != item.item_id
            ]
            if in_combat:
                player.combat_item_used_this_turn = True

            new_version = world["version"] + 1
            payload = {
                "action": "use_item",
                "player_id": player.entity_id,
                "item_id": item.item_id,
                "item_name": item.name,
                "player_acted": True,
                "healed_hp": healed_hp,
                "healed_mp": healed_mp,
                "hp": player.hp,
                "mp": player.mp,
                "player_hp": player.hp,
                "player_mp": player.mp,
                "player_is_alive": player.is_alive,
                "quick_action": in_combat,
                "enemy_turns": [],
                "combat_ended": False,
                "victory": False,
            }
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
                events=[(new_version, "use_item", payload)],
            )
            return {"version": new_version, **payload}

    def unlock_target(
        self,
        target_node_id: str | None = None,
        key_item_id: str | None = None,
        player_id: str = "player_1",
    ) -> dict:
        """确定性开锁原语：守住铁律——背包中没有匹配钥匙绝不允许强行开锁"""
        with self._lock:
            world = self.store.get_world()
            player = self.store.get_entity(player_id)
            if world is None or player is None:
                raise ValueError("世界或玩家不存在")
            self._ensure_game_active(world, player)

            current_node = self.store.get_node(world["current_node_id"])
            if current_node is None:
                raise ValueError("当前节点不存在")

            def _key_matches_node(placed_item: PlacedItem, node_obj: MapNode) -> bool:
                it = placed_item.item
                if key_item_id and it.item_id != key_item_id:
                    return False
                if it.item_type != "key" and not it.key_tag:
                    return False
                req = (node_obj.required_key or "").strip()
                if not req:
                    return True
                return it.key_tag == req or it.name == req

            target_node: MapNode | None = None
            if target_node_id:
                if (
                    target_node_id != current_node.node_id
                    and target_node_id not in current_node.neighbor_nodes
                ):
                    raise ValueError(f"目标区域 {target_node_id} 与当前位置不相邻，无法开锁")
                target_node = self.store.get_node(target_node_id)
            elif current_node.is_locked:
                target_node = current_node
            else:
                locked_neighbors = [
                    cand
                    for nid in current_node.neighbor_nodes
                    if (cand := self.store.get_node(nid)) is not None and cand.is_locked
                ]
                # 若指定了钥匙，优先匹配能开启的上锁相邻节点
                target_node = next(
                    (
                        cand
                        for cand in locked_neighbors
                        if any(_key_matches_node(p, cand) for p in player.inventory.items)
                    ),
                    locked_neighbors[0] if locked_neighbors else None,
                )

            if target_node is None or not target_node.is_locked:
                raise ValueError("当前位置及相邻区域没有需要开锁的目标")

            req_key = (target_node.required_key or "").strip()
            matched_key = next(
                (p for p in player.inventory.items if _key_matches_node(p, target_node)),
                None,
            )
            if matched_key is None:
                key_label = req_key or "对应钥匙"
                raise ValueError(f"背包中缺少钥匙「{key_label}」，无法开启【{target_node.node_name}】的锁！")

            target_node.is_locked = False
            player.inventory.items = [
                p for p in player.inventory.items if p.item.item_id != matched_key.item.item_id
            ]

            new_version = world["version"] + 1
            payload = {
                "action": "unlock",
                "player_id": player.entity_id,
                "target_node_id": target_node.node_id,
                "target_node_name": target_node.node_name,
                "used_key_id": matched_key.item.item_id,
                "used_key_name": matched_key.item.name,
            }
            self.store.commit_turn(
                version=new_version,
                action_count=world["action_count"],
                current_node_id=world["current_node_id"],
                expected_version=world["version"],
                entities=[player],
                nodes=[target_node],
                events=[(new_version, "unlock", payload)],
            )
            return {"version": new_version, **payload}
