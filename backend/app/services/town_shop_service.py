"""营地整备、行商交易与遗物宝箱交互服务模块。

设计原则：
1. 开闭原则（OCP）：营地服务项通过 `_TOWN_SERVICE_HANDLERS` 分发，行商商品类型通过
   `_SHOP_OFFER_HANDLERS` 分发，新增营地服务或商品种类只需注册处理器，无需修改事务落库主流程。
2. 单一职责（SRP）：仅负责城镇/商铺/宝箱的确定性交互与状态持久化，通用上下文加载由
   `GameService._load_active_context` 统一提供。
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.core.models import Entity, EventType, ShopOffer
from app.services.rules.entity_rules import cleanse_first_negative_status

# 营地整备与宝箱回收的确定性数值常量
CAMP_REST_HP_RATIO = 0.6
CAMP_REST_MP_RATIO = 0.6
CAMP_REST_MIN_HP = 15
CAMP_REST_MIN_MP = 10
CAMP_REST_STRESS_RELIEF = 25
RESUPPLY_GAIN = 4
CALM_MIND_STRESS_RELIEF = 40
CALM_MIND_MP_RATIO = 0.3
CALM_MIND_MIN_MP = 8
SHOP_SUPPLY_GAIN = 4
SHOP_CLEANSE_STRESS_RELIEF = 30
TREASURE_SALVAGE_GOLD = 45
TREASURE_SALVAGE_SUPPLIES = 2


@dataclass
class _TownServiceResult:
    """单次营地整备服务的数值变更摘要。"""

    summary: str
    healed_hp: int = 0
    healed_mp: int = 0
    supplies_delta: int = 0
    stress_delta: int = 0
    cleared_status: str | None = None


def _apply_camp_rest(player: Entity, _skill_id: str | None, _upgrade_fn: Callable[[Entity, str], str]) -> _TownServiceResult:
    healed_hp = min(player.max_hp - player.hp, max(CAMP_REST_MIN_HP, int(round(player.max_hp * CAMP_REST_HP_RATIO))))
    healed_mp = min(player.max_mp - player.mp, max(CAMP_REST_MIN_MP, int(round(player.max_mp * CAMP_REST_MP_RATIO))))
    player.hp += healed_hp
    player.mp += healed_mp
    stress_before = player.stress
    player.stress = max(0, player.stress - CAMP_REST_STRESS_RELIEF)
    stress_delta = player.stress - stress_before
    cleared_status = cleanse_first_negative_status(player)
    summary = f"营地休整：+{healed_hp}HP +{healed_mp}MP，压力 {stress_delta}"
    if cleared_status:
        summary += f"，清除「{cleared_status}」"
    return _TownServiceResult(
        summary=summary,
        healed_hp=healed_hp,
        healed_mp=healed_mp,
        stress_delta=stress_delta,
        cleared_status=cleared_status,
    )


def _apply_resupply(player: Entity, _skill_id: str | None, _upgrade_fn: Callable[[Entity, str], str]) -> _TownServiceResult:
    before_supplies = player.supplies
    player.supplies = min(player.max_supplies, player.supplies + RESUPPLY_GAIN)
    supplies_delta = player.supplies - before_supplies
    return _TownServiceResult(
        summary=f"补充远征补给：+{supplies_delta} 补给（当前 {player.supplies}/{player.max_supplies}）",
        supplies_delta=supplies_delta,
    )


def _apply_upgrade_skill(player: Entity, skill_id: str | None, upgrade_fn: Callable[[Entity, str], str]) -> _TownServiceResult:
    target_skill_id = skill_id or (player.skills[0].skill_id if player.skills else None)
    if not target_skill_id:
        raise ValueError("当前没有可强化的技能")
    upgraded_name = upgrade_fn(player, target_skill_id)
    return _TownServiceResult(
        summary=f"营火磨砺战技：强化为「{upgraded_name}」（威力提升、MP 消耗降低）",
    )


def _apply_calm_mind(player: Entity, _skill_id: str | None, _upgrade_fn: Callable[[Entity, str], str]) -> _TownServiceResult:
    stress_before = player.stress
    player.stress = max(0, player.stress - CALM_MIND_STRESS_RELIEF)
    stress_delta = player.stress - stress_before
    healed_mp = min(player.max_mp - player.mp, max(CALM_MIND_MIN_MP, int(round(player.max_mp * CALM_MIND_MP_RATIO))))
    player.mp += healed_mp
    return _TownServiceResult(
        summary=f"静心整备：压力 {stress_delta}，+{healed_mp}MP",
        healed_mp=healed_mp,
        stress_delta=stress_delta,
    )


_TownServiceHandler = Callable[[Entity, str | None, Callable[[Entity, str], str]], _TownServiceResult]

_TOWN_SERVICE_HANDLERS: dict[str, _TownServiceHandler] = {
    "camp_rest": _apply_camp_rest,
    "resupply": _apply_resupply,
    "upgrade_skill": _apply_upgrade_skill,
    "calm_mind": _apply_calm_mind,
}


def _apply_shop_item_offer(player: Entity, offer: ShopOffer) -> str:
    if offer.item is not None:
        player.inventory.pending_loot.append(offer.item.model_copy(deep=True))
        return f"花费 {offer.price} 金币购入「{offer.label}」（已放入战利品区）"
    return f"花费 {offer.price} 金币购入「{offer.label}」"


def _apply_shop_supply_offer(player: Entity, offer: ShopOffer) -> str:
    before_supplies = player.supplies
    player.supplies = min(player.max_supplies, player.supplies + SHOP_SUPPLY_GAIN)
    return f"花费 {offer.price} 金币购买补给包（+{player.supplies - before_supplies} 补给）"


def _apply_shop_cleanse_offer(player: Entity, offer: ShopOffer) -> str:
    cleared_status = cleanse_first_negative_status(player)
    stress_before = player.stress
    player.stress = max(0, player.stress - SHOP_CLEANSE_STRESS_RELIEF)
    extra_text = f"，清除「{cleared_status}」" if cleared_status else ""
    return f"花费 {offer.price} 金币接受净化：压力 {player.stress - stress_before}{extra_text}"


_ShopOfferHandler = Callable[[Entity, ShopOffer], str]

_SHOP_OFFER_HANDLERS: dict[str, _ShopOfferHandler] = {
    "item": _apply_shop_item_offer,
    "supply": _apply_shop_supply_offer,
    "cleanse": _apply_shop_cleanse_offer,
}


class TownShopMixin:
    """城镇/营地有限整备、行商买卖与遗物宝箱 3 选 1 交互。"""

    def town_rest(self, player_id: str = "player_1") -> dict:
        """聊天指令休整入口：严格复用城镇有限整备配额（camp_rest），防止绕过次数上限叠加收益。"""
        result = self.town_action(action_type="camp_rest", player_id=player_id)
        return {
            **result,
            "cleared_effects": [result["cleared_status"]] if result.get("cleared_status") else [],
        }

    def town_action(
        self,
        action_type: str,
        player_id: str = "player_1",
        skill_id: str | None = None,
    ) -> dict:
        """营火/城镇有限整备操作：camp_rest / resupply / calm_mind / upgrade_skill / leave_town。"""
        if action_type != "leave_town" and action_type not in _TOWN_SERVICE_HANDLERS:
            raise ValueError(f"不支持的城镇操作: {action_type}")

        with self._lock:
            world, current_node, player = self._load_active_context(player_id)
            active_event = current_node.active_event
            if current_node.event_resolved or active_event is None:
                raise ValueError(f"【{current_node.node_name}】的整备已经结束，可以前往下一区域")
            if active_event.event_type != EventType.REST:
                raise ValueError(f"当前位于【{current_node.node_name}】，非城镇整备节点")

            if action_type == "leave_town":
                active_event.resolved = True
                active_event.resolution_summary = "已完成营地整备，准备继续远征。"
                current_node.active_event = active_event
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

            service_result = _TOWN_SERVICE_HANDLERS[action_type](
                player, skill_id, self._upgrade_skill_in_place
            )

            current_node.town_services_used += 1
            remaining_services = max(
                0, current_node.town_services_limit - current_node.town_services_used
            )
            if remaining_services == 0:
                active_event.resolved = True
                active_event.resolution_summary = service_result.summary
                current_node.active_event = active_event
                current_node.event_resolved = True

            new_version = world["version"] + 1
            payload = {
                "action_type": action_type,
                "healed_hp": service_result.healed_hp,
                "healed_mp": service_result.healed_mp,
                "supplies_delta": service_result.supplies_delta,
                "stress_delta": service_result.stress_delta,
                "cleared_status": service_result.cleared_status,
                "remaining_services": remaining_services,
                "event_resolved": current_node.event_resolved,
                "hp": player.hp,
                "mp": player.mp,
                "stress": player.stress,
                "supplies": player.supplies,
                "summary": service_result.summary,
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
            active_event = current_node.active_event
            if (
                current_node.event_resolved
                or active_event is None
                or active_event.event_type != EventType.SHOP
            ):
                raise ValueError("当前不在可交易的行商节点")
            offer = next((o for o in active_event.shop_offers if o.offer_id == offer_id), None)
            if offer is None:
                raise ValueError("商品不存在")
            if offer.purchased:
                raise ValueError(f"「{offer.label}」已售罄")
            if player.gold < offer.price:
                raise ValueError(f"金币不足！需要 {offer.price} 金币，当前仅剩 {player.gold}")

            player.gold -= offer.price
            offer.purchased = True
            handler = _SHOP_OFFER_HANDLERS.get(offer.kind, _apply_shop_item_offer)
            summary = handler(player, offer)

            current_node.active_event = active_event
            new_version = world["version"] + 1
            payload = {
                "offer_id": offer_id,
                "price": offer.price,
                "gold": player.gold,
                "summary": summary,
            }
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
            active_event = current_node.active_event
            if (
                current_node.event_resolved
                or active_event is None
                or active_event.event_type != EventType.SHOP
            ):
                raise ValueError("当前不在行商节点或交易已结束")
            active_event.resolved = True
            active_event.resolution_summary = "离开行商摊位，继续远征。"
            current_node.active_event = active_event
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
            active_event = current_node.active_event
            if (
                current_node.event_resolved
                or active_event is None
                or active_event.event_type != EventType.TREASURE
            ):
                raise ValueError("当前不在遗物宝箱节点或宝箱已开启")

            if item_id is None:
                player.gold += TREASURE_SALVAGE_GOLD
                before_supplies = player.supplies
                player.supplies = min(player.max_supplies, player.supplies + TREASURE_SALVAGE_SUPPLIES)
                summary = (
                    f"放弃遗物，回收了 +{TREASURE_SALVAGE_GOLD} 金币"
                    f"与 +{player.supplies - before_supplies} 补给"
                )
            else:
                chosen_item = next(
                    (item for item in active_event.treasure_choices if item.item_id == item_id),
                    None,
                )
                if chosen_item is None:
                    raise ValueError("宝箱中不存在该遗物")
                player.inventory.pending_loot.append(chosen_item.model_copy(deep=True))
                summary = f"从遗物宝箱中选取了「{chosen_item.name}」（已放入战利品区）"

            active_event.resolved = True
            active_event.resolution_summary = summary
            current_node.active_event = active_event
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
