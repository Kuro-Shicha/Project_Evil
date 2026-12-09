from app.core.dice import CheckOutcome, roll_check
from app.core.models import Attributes, Entity, MapNode, NodeType, StatusEffect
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
    def __init__(self, store: GameStore):
        self.store = store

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
        )

        self.store.reset()
        for node in tpl.nodes:
            node_copy = node.model_copy(
                update={"visited": node.node_id == tpl.start_node_id}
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

    def get_snapshot(self) -> dict:
        # 从数据库读取最新权威状态（F5 刷新直接用它恢复）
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
        if current_node:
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

        # 检查目标节点是否与当前节点相连
        if target_node_id not in current_node.neighbor_nodes:
            raise ValueError(f"无法从【{current_node.node_name}】直接前往【{target_node.node_name}】")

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
                "to_type": target_node.node_type.value,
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
