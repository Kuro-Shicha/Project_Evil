"""节点生成纯规则：随机敌人构造、遗物兜底、行商货架与宝箱选项构建（无 DB 依赖）。"""

from collections.abc import Callable
import random
from typing import Any
import uuid

from app.core.models import Attributes, Entity, Item, MapNode, ShopOffer


def build_random_enemy(
    node: MapNode, genre: str, enemy_strength: float = 1.0
) -> Entity:
    """动态构造匹配节点难度与敌人强度倍率的普通敌人、精英或终局首领（确保 Boss > 精英 > 普通）。"""
    is_cyber = "赛博" in genre
    strength_mult = max(0.5, min(2.0, float(enemy_strength)))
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


def fallback_relic_items(count: int, genre: str) -> list[Item]:
    """当 LLM 离线或超时时，为行商/遗物宝箱提供确定性异形遗物兜底，绝不出现空箱。"""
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


def build_shop_offers(
    node: MapNode,
    world_meta: dict[str, Any],
    player: Entity | None,
    *,
    safe_generate_loot_fn: Callable[..., tuple[list[Item], Any]],
) -> list[ShopOffer]:
    """构建行商补给站的确定性商品列表（遗物 + 消耗品 + 补给 + 净化服务）。"""
    fortune_val = player.get_effective_attributes().fortune if player else 40
    items, _ = safe_generate_loot_fn(
        world={"meta": world_meta},
        fortune_value=fortune_val,
        count=2,
        context=f"【{node.node_name}】行商摊位出售的异形装备",
    )
    if not items:
        items = fallback_relic_items(2, str(world_meta.get("genre") or ""))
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


def build_treasure_choices(
    node: MapNode,
    world_meta: dict[str, Any],
    player: Entity | None,
    *,
    safe_generate_loot_fn: Callable[..., tuple[list[Item], Any]],
) -> list[Item]:
    """构建遗物宝箱的 3 选 1 异形道具列表（离线时自动降级到本地异形遗物池）。"""
    fortune_val = (player.get_effective_attributes().fortune if player else 40) + 15
    items, _ = safe_generate_loot_fn(
        world={"meta": world_meta},
        fortune_value=fortune_val,
        count=3,
        context=f"【{node.node_name}】遗物宝箱中的珍藏道具",
    )
    if len(items) < 3:
        extra = fallback_relic_items(3 - len(items), str(world_meta.get("genre") or ""))
        items.extend(extra)
    return items[:3]
