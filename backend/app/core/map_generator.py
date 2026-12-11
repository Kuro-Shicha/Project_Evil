import random

from app.core.models import Attributes, Entity, MapGenConfig, MapNode, NodeType, NodeWeightConfig


def _pick_node_type(weights_cfg: NodeWeightConfig) -> NodeType:
    """按玩家配置的权重随机分配中间层节点类型"""
    return random.choices(
        [NodeType.TOWN, NodeType.EVENT, NodeType.COMBAT],
        weights=[weights_cfg.town, weights_cfg.event, weights_cfg.combat],
        k=1,
    )[0]


def _scale_enemy_by_strength(enemy: Entity, strength: float) -> Entity:
    """按敌人强度倍率缩放预设敌人的六维属性与血量（钳位在合法区间）"""
    if abs(strength - 1.0) < 1e-3:
        return enemy.model_copy(deep=True)
    raw_attrs = enemy.attributes.model_dump()
    scaled_attrs = {
        k: max(15, min(95, int(round(v * strength)))) for k, v in raw_attrs.items()
    }
    scaled_hp = max(25, int(round(enemy.max_hp * strength)))
    return enemy.model_copy(
        deep=True,
        update={
            "attributes": Attributes(**scaled_attrs),
            "hp": scaled_hp,
            "max_hp": scaled_hp,
        },
    )


def _assign_route_profile(
    node_type: NodeType,
    layer_idx: int,
    total_layers: int,
    slot: int,
    count: int,
    strength: float,
    force_elite: bool = False,
) -> tuple[str, str, int, str | None, int]:
    """
    为节点分配清晰的路线取舍属性：(risk_level, reward_hint, supply_cost, special_tag, difficulty)
    - 城镇：safe / rest / 1 补给（起点 0）
    - 精英战斗：elite / rare_loot / 2 补给 / 高难度
    - 普通战斗：normal / loot / 1 补给
    - 事件：normal / supply 或 loot / 1 补给
    """
    is_start = layer_idx == 0
    is_boss = layer_idx == total_layers - 1
    depth_ratio = layer_idx / max(1, total_layers - 1)

    if is_start:
        return "safe", "rest", 0, "sanctuary", 0
    if is_boss:
        boss_diff = max(8, min(26, int(round((14 + depth_ratio * 4) * strength))))
        return "boss", "rare_loot", 2, "boss", boss_diff

    base_diff = int(round((3 + depth_ratio * 13 + random.randint(0, 2)) * strength))
    base_diff = max(2, min(22, base_diff))

    if node_type == NodeType.TOWN:
        return "safe", "rest", 1, "sanctuary", max(0, base_diff - 4)
    if node_type == NodeType.SHOP:
        return "safe", "supply", 1, "shop", max(0, base_diff - 4)
    if node_type == NodeType.TREASURE:
        return "safe", "rare_loot", 1, "treasure", max(0, base_diff - 4)

    if node_type == NodeType.COMBAT:
        can_elite = layer_idx >= 2 and layer_idx < total_layers - 1
        is_elite = force_elite or (can_elite and slot == count - 1 and random.random() < 0.45)
        if is_elite:
            elite_diff = max(5, min(24, base_diff + 4))
            return "elite", "rare_loot", 2, "elite", elite_diff
        return "normal", "loot", 1, None, base_diff

    # EVENT 节点：偏向补给或战利品
    reward = "supply" if (slot == 0 or random.random() < 0.55) else "loot"
    return "normal", reward, 1, None, base_diff


def generate_layered_map_skeleton(
    preset_enemies: list[Entity] | None = None,
    num_layers: int = 9,
    map_config: MapGenConfig | None = None,
) -> tuple[list[MapNode], list[Entity], str]:
    """
    根据 MapGenConfig 确定性生成带路线取舍的分层地图骨架（支持 3~16 层、最多 50+ 节点）：
    - 第 0 层：起点城镇（safe / rest / 0 补给）
    - 中间层：每层至少 2 条有差异的路线（如安全休整/补给事件 vs 普通/高风险精英战斗）
    - 每隔 3 层保底配置 1 个城镇整备节点；深度 >= 2 层保底生成精英高风险高回报节点
    - 末层：终局首领节点（boss / rare_loot）
    """
    cfg = map_config or MapGenConfig(num_layers=max(3, min(16, num_layers)))
    total_layers = max(3, min(16, cfg.num_layers))
    min_per = max(1, min(4, cfg.min_nodes_per_layer))
    max_per = max(min_per, min(4, cfg.max_nodes_per_layer))
    strength = cfg.enemy_strength

    layers: list[list[MapNode]] = []
    letters = "ABCDEFGH"

    # 1. 生成各层节点骨架，并确保每层路线有明确差异与取舍
    for layer_idx in range(total_layers):
        layer_nodes: list[MapNode] = []
        if layer_idx == 0 or layer_idx == total_layers - 1:
            count = 1
        else:
            count = random.randint(min_per, max_per)

        # 为本层规划类型序列，保证 >=2 个节点时不会全部同质
        if layer_idx == 0:
            types = [NodeType.TOWN]
        elif layer_idx == total_layers - 1:
            types = [NodeType.COMBAT]
        else:
            types = [_pick_node_type(cfg.node_weights) for _ in range(count)]
            # 定期在第 3, 6, 9, 12 层（或终局前一层）安插营火整备路线
            if cfg.node_weights.town > 0 and (
                layer_idx % 3 == 0 or (total_layers >= 5 and layer_idx == total_layers - 2)
            ):
                if NodeType.TOWN not in types:
                    types[0] = NodeType.TOWN

            # 中段固定安插 1 个遗物宝箱节点（得偿所愿），前中段与 Boss 前一层安插行商补给站（仅当非纯战斗地图时）
            allow_utility = cfg.node_weights.town > 0 or cfg.node_weights.event > 0
            mid_layer = total_layers // 2
            if allow_utility and total_layers >= 5 and layer_idx == mid_layer and count >= 2:
                types[min(1, count - 1)] = NodeType.TREASURE
            if allow_utility and total_layers >= 5 and layer_idx in (2, total_layers - 2) and count >= 2:
                shop_slot = 1 if types[0] == NodeType.TOWN else 0
                if types[shop_slot] not in (NodeType.TOWN, NodeType.TREASURE):
                    types[shop_slot] = NodeType.SHOP

            # 若本层有 >=2 个节点且全部同类型，在允许（权重 > 0）的类型中制造路线差异
            if count >= 2 and len(set(types)) == 1:
                if types[0] == NodeType.COMBAT:
                    if cfg.node_weights.event > 0:
                        types[0] = NodeType.EVENT
                    elif cfg.node_weights.town > 0:
                        types[0] = NodeType.TOWN
                elif types[0] == NodeType.EVENT:
                    if cfg.node_weights.combat > 0:
                        types[-1] = NodeType.COMBAT
                    elif cfg.node_weights.town > 0:
                        types[-1] = NodeType.TOWN
                else:
                    if cfg.node_weights.combat > 0:
                        types[-1] = NodeType.COMBAT
                    elif cfg.node_weights.event > 0:
                        types[-1] = NodeType.EVENT

            # 排序让“营火 → 行商 → 宝箱 → 不期而遇 → 普通战 → 精英战”呈清晰上下分层，方便路线规划
            type_order = {
                NodeType.TOWN: 0,
                NodeType.SHOP: 1,
                NodeType.TREASURE: 2,
                NodeType.EVENT: 3,
                NodeType.COMBAT: 4,
            }
            types.sort(key=lambda t: type_order[t])

        # 每隔 2~3 层（layer >= 2）在最末槽位的战斗节点安排 1 个高风险精英路线
        force_elite_slot = -1
        if 2 <= layer_idx < total_layers - 1 and (layer_idx % 2 == 0 or layer_idx == total_layers - 2):
            combat_slots = [idx for idx, t in enumerate(types) if t == NodeType.COMBAT]
            if combat_slots:
                force_elite_slot = combat_slots[-1]

        for slot in range(count):
            is_start = layer_idx == 0
            is_boss = layer_idx == total_layers - 1
            node_id = (
                "node_start"
                if is_start
                else ("node_boss" if is_boss else f"node_{layer_idx}_{slot}")
            )
            node_type = types[slot]
            risk_level, reward_hint, supply_cost, special_tag, difficulty = _assign_route_profile(
                node_type=node_type,
                layer_idx=layer_idx,
                total_layers=total_layers,
                slot=slot,
                count=count,
                strength=strength,
                force_elite=(slot == force_elite_slot),
            )

            if is_start:
                placeholder_name = "起点营地"
            elif is_boss:
                placeholder_name = "终局首领"
            elif risk_level == "elite":
                placeholder_name = f"精英险地 {layer_idx}{letters[slot]}"
            elif node_type == NodeType.TOWN:
                placeholder_name = f"营火休整 {layer_idx}{letters[slot]}"
            elif node_type == NodeType.SHOP:
                placeholder_name = f"诡意行商 {layer_idx}{letters[slot]}"
            elif node_type == NodeType.TREASURE:
                placeholder_name = f"遗物宝箱 {layer_idx}{letters[slot]}"
            elif node_type == NodeType.COMBAT:
                placeholder_name = f"敌阵区域 {layer_idx}{letters[slot]}"
            else:
                placeholder_name = f"不期而遇 {layer_idx}{letters[slot]}"

            layer_nodes.append(
                MapNode(
                    node_id=node_id,
                    node_name=placeholder_name,
                    node_type=node_type,
                    description="",
                    difficulty=difficulty,
                    risk_level=risk_level,  # type: ignore[arg-type]
                    reward_hint=reward_hint,  # type: ignore[arg-type]
                    supply_cost=supply_cost,
                    special_tag=special_tag,
                    neighbor_nodes=[],
                    enemy_ids=[],
                    visited=is_start,
                    event_resolved=False,
                    active_event=None,
                    layer=layer_idx,
                    is_boss_node=is_boss,
                    content_generated=False,
                )
            )
        layers.append(layer_nodes)

    # 若城镇权重 > 0 且中间层尚未滚出城镇节点，保底插入 1 个休整节点优化节奏
    mid_nodes = [n for grp in layers[1:-1] for n in grp]
    if cfg.node_weights.town > 0 and mid_nodes and not any(n.node_type == NodeType.TOWN for n in mid_nodes):
        pick = mid_nodes[len(mid_nodes) // 2]
        pick.node_type = NodeType.TOWN
        pick.node_name = f"休整营地 {pick.layer}"
        pick.difficulty = max(0, pick.difficulty - 6)
        pick.risk_level = "safe"
        pick.reward_hint = "rest"
        pick.supply_cost = 1
        pick.special_tag = "sanctuary"

    # 2. 层间单向连边（杀戮尖塔 / 集成战略式不可逆分层 DAG，每一次岔路选择都是路线承诺）
    def _connect(a: MapNode, b: MapNode) -> None:
        if b.node_id not in a.neighbor_nodes:
            a.neighbor_nodes.append(b.node_id)

    for layer_idx in range(total_layers - 1):
        cur_layer = layers[layer_idx]
        next_layer = layers[layer_idx + 1]

        for i, node in enumerate(cur_layer):
            mapped = (
                round(i * (len(next_layer) - 1) / max(1, len(cur_layer) - 1))
                if len(cur_layer) > 1
                else 0
            )
            if len(cur_layer) == 1:
                for nxt in next_layer:
                    _connect(node, nxt)
            else:
                _connect(node, next_layer[mapped])
                candidates = [
                    idx for idx in (mapped - 1, mapped + 1) if 0 <= idx < len(next_layer)
                ]
                # 提高分叉率至 70%，让大多数节点都能在下一层做出路线取舍
                if candidates and random.random() < 0.70:
                    _connect(node, next_layer[random.choice(candidates)])

        for j, nxt in enumerate(next_layer):
            if not any(nxt.node_id in prev.neighbor_nodes for prev in cur_layer):
                nearest_i = min(
                    len(cur_layer) - 1,
                    round(j * (len(cur_layer) - 1) / max(1, len(next_layer) - 1)),
                )
                _connect(cur_layer[nearest_i], nxt)

    # 3. 若剧本附带预设敌人则按强度缩放；否则留空，进入节点时按世界观动态生成敌人与首领
    cloned_enemies: list[Entity] = [
        _scale_enemy_by_strength(e, strength) for e in (preset_enemies or [])
    ]
    if cloned_enemies:
        boss_enemy = max(cloned_enemies, key=lambda e: e.max_hp)
        layers[-1][0].enemy_ids = [boss_enemy.entity_id]

    all_nodes = [n for grp in layers for n in grp]
    return all_nodes, cloned_enemies, layers[0][0].node_id
