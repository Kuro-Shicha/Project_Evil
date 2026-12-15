"""营地整备、行商交易与遗物宝箱交互服务模块。"""

from app.core.models import EventType
from app.services.rules.entity_rules import cleanse_first_negative_status


class TownShopMixin:
    """城镇/营地有限整备、行商买卖与遗物宝箱 3 选 1 交互。"""

    def town_rest(self, player_id: str = "player_1") -> dict:
        """聊天指令休整入口：严格复用城镇有限整备配额（camp_rest），防止绕过次数上限叠加收益。"""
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
        """营火/城镇有限整备操作：camp_rest(休整) / resupply(补给) / calm_mind(减压) / upgrade_skill(磨砺战技) / leave_town(启程)。"""
        valid_actions = ("camp_rest", "resupply", "calm_mind", "upgrade_skill", "leave_town")
        if action_type not in valid_actions:
            raise ValueError(f"不支持的城镇操作: {action_type}")

        with self._lock:
            world, current_node, player = self._load_active_context(player_id)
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
                cleared_status = cleanse_first_negative_status(player)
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
        """在行商补给站购买商品（零延迟确定性交易）。"""
        with self._lock:
            world, current_node, player = self._load_active_context(player_id)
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
                cleared = cleanse_first_negative_status(player)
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
        """结束行商交易并解锁下一层移动。"""
        with self._lock:
            world, current_node, _player = self._load_active_context(player_id)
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
        """在遗物宝箱节点 3 选 1 拾取道具（或传 item_id=None 折换金币与补给）。"""
        with self._lock:
            world, current_node, player = self._load_active_context(player_id)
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
