from app.core.dice import CheckOutcome, roll_check
from app.core.models import Attributes, Entity, MapNode, NodeType
from app.database.store import GameStore


class GameService:
    def __init__(self, store: GameStore):
        self.store = store

    def init_demo_world(self) -> dict:
        # 创建 3 个连通的测试地图节点
        node1 = MapNode(
            node_id="node_1",
            node_name="起点酒馆",
            node_type=NodeType.TOWN,
            difficulty=0,
            neighbor_nodes=["node_2"],
            visited=True,
        )
        node2 = MapNode(
            node_id="node_2",
            node_name="迷雾森林",
            node_type=NodeType.EVENT,
            difficulty=5,
            neighbor_nodes=["node_1", "node_3"],
            visited=False,
        )
        node3 = MapNode(
            node_id="node_3",
            node_name="阴暗山洞",
            node_type=NodeType.COMBAT,
            difficulty=10,
            neighbor_nodes=["node_2"],
            visited=False,
        )

        # 创建测试玩家（60 点自由属性 + 每项基础 30，开局 0 颗额外骰）
        player = Entity(
            entity_id="player_1",
            name="测试玩家",
            is_player=True,
            attributes=Attributes.from_player_allocation(
                strength=20, dexterity=15, intelligence=10, fortune=10, will=5
            ),
            hp=100,
            max_hp=100,
            mp=50,
            max_mp=50,
            extra_dice=[],
            status_effects=[],
        )

        # 创建测试敌人
        enemy = Entity(
            entity_id="enemy_1",
            name="测试敌人",
            is_player=False,
            attributes=Attributes(
                strength=45,
                dexterity=40,
                intelligence=30,
                fortune=35,
                will=35,
                tolerance=40,
            ),
            hp=80,
            max_hp=80,
            mp=30,
            max_mp=30,
            extra_dice=[4, 6],
            status_effects=[],
        )

        # 写入 SQLite
        for node in (node1, node2, node3):
            self.store.save_node(node)
        self.store.save_entity(player)
        self.store.save_entity(enemy)
        self.store.save_world(version=0, action_count=0, current_node_id="node_1")

        return self.get_snapshot()

    def get_snapshot(self) -> dict:
        # 从数据库读取最新权威状态（F5 刷新直接用它恢复）
        world = self.store.get_world()
        if world is None:
            raise RuntimeError("世界尚未初始化，请先调用 init_demo_world()")
        current_node = self.store.get_node(world["current_node_id"])
        return {
            "world": world,
            "current_node": current_node.model_dump(mode="json") if current_node else None,
            "entities": [e.model_dump(mode="json") for e in self.store.list_entities()],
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

        # 检查目标节点是否与当前节点相连
        if target_node_id not in current_node.neighbor_nodes:
            raise ValueError(f"无法从【{current_node.node_name}】直接前往【{target_node.node_name}】")

        # 更新节点与世界进度
        target_node.visited = True
        new_action_count = world["action_count"] + 1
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
                "action_count": new_action_count,
            },
        )

        # 每移动 5 次，触发一次运气判定，成功获得一颗额外骰子
        bonus_dice_event = None
        if new_action_count % 5 == 0:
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
                    # 满 5 颗时，如果新骰子面数更大则替换最小的那颗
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

    def attack(self, attacker_id: str, defender_id: str) -> dict:
        world = self.store.get_world()
        if world is None:
            raise RuntimeError("世界尚未初始化")

        current_node = self.store.get_node(world["current_node_id"])
        attacker = self.store.get_entity(attacker_id)
        defender = self.store.get_entity(defender_id)

        if attacker is None or defender is None or current_node is None:
            raise ValueError("攻击者、目标或当前节点不存在")

        # 判断攻击者和防御者是否存活（守住不变量 1：死人不可再被交互/攻击）
        if not attacker.is_alive:
            raise ValueError(f"{attacker.name}已死亡，无法攻击")
        if not defender.is_alive:
            raise ValueError(f"{defender.name}已死亡，无法再次攻击")

        # 攻击判定
        strength = attacker.get_effective_attributes().strength
        tolerance = defender.get_effective_attributes().tolerance
        attack_result = roll_check(
            strength,
            extra_dice=attacker.extra_dice,
            difficulty=current_node.difficulty,
        )
        outcome = attack_result["outcome"]

        # 基础伤害：用力量与耐受差值保底（避免 final_value 越小伤害越低的反转）
        base_damage = max(8, strength // 2 - tolerance // 4)
        damage = 0
        backlash_damage = 0

        if outcome == CheckOutcome.CRITICAL_SUCCESS:
            # 大成功：造成额外伤害
            damage = base_damage + 10
        elif outcome == CheckOutcome.SUCCESS:
            # 普通成功：造成基础伤害
            damage = base_damage
        elif outcome == CheckOutcome.HARD_SUCCESS:
            # 艰难成功：伤害降低
            damage = max(1, base_damage - 5)
        elif outcome == CheckOutcome.CRITICAL_FAILURE:
            # 大失败：攻击者受到反噬伤害
            backlash_damage = 5
            attacker.hp = max(0, attacker.hp - backlash_damage)
            if attacker.hp == 0:
                attacker.is_alive = False
        else:
            # 普通失败：不造成伤害
            pass

        if damage > 0:
            defender.hp = max(0, defender.hp - damage)
            if defender.hp == 0:
                defender.is_alive = False

        # 写回 SQLite 并递增版本号
        new_version = world["version"] + 1
        self.store.save_entity(attacker)
        self.store.save_entity(defender)
        self.store.save_world(
            version=new_version,
            action_count=world["action_count"],
            current_node_id=world["current_node_id"],
        )

        # 把枚举转成字符串方便存 JSON 事件
        serializable_roll = {**attack_result, "outcome": outcome.value}
        event_payload = {
            "attacker_id": attacker.entity_id,
            "defender_id": defender.entity_id,
            "attack_result": serializable_roll,
            "damage": damage,
            "backlash_damage": backlash_damage,
            "attacker_hp": attacker.hp,
            "defender_hp": defender.hp,
            "defender_is_alive": defender.is_alive,
        }
        self.store.append_event(version=new_version, event_type="attack", payload=event_payload)

        if not defender.is_alive:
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

        return {
            "version": new_version,
            **event_payload,
        }


if __name__ == "__main__":
    store = GameStore("sqlite:///:memory:")
    service = GameService(store)

    # 1. 初始化世界
    snap = service.init_demo_world()
    print("初始化完成，当前节点:", snap["current_node"]["node_name"])

    # 2. 连续移动 5 次，触发运气掉骰子机制
    route = ["node_2", "node_3", "node_2", "node_1", "node_2"]
    for target in route:
        res = service.move_to(target)
        print(f"移动到 {res['current_node']['node_name']} (第 {res['action_count']} 次行动, v{res['version']})")
        if res["bonus_dice_event"]:
            print("  -> 触发 5 次行动运气判定:", res["bonus_dice_event"])

    # 3. 发动一次攻击
    atk = service.attack("player_1", "enemy_1")
    print(
        f"攻击结果: {atk['attack_result']['outcome']} | "
        f"伤害={atk['damage']} | 反噬={atk['backlash_damage']} | "
        f"敌人剩余HP={atk['defender_hp']} (v{atk['version']})"
    )
