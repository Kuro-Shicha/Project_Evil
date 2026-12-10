import random

from app.core.models import Attributes, Entity, MapGenConfig, MapNode, NodeType, NodeWeightConfig


def _pick_node_type(layer: int, num_layers: int, weights_cfg: NodeWeightConfig) -> NodeType:
    """按深度层级与玩家配置的权重分配节点类型（起点固定为城镇，末层固定为首领战）"""
    if layer == 0:
        return NodeType.TOWN
    if layer == num_layers - 1:
        return NodeType.COMBAT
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


def generate_layered_map_skeleton(
    preset_enemies: list[Entity] | None = None,
    num_layers: int = 5,
    map_config: MapGenConfig | None = None,
) -> tuple[list[MapNode], list[Entity], str]:
    """
    根据玩家配置的 MapGenConfig 确定性生成分层随机地图骨架（100% 连通、难度逐层递增）：
    - 第 0 层：1 个起点节点（town，难度 0）
    - 第 1 ~ num_layers-2 层：每层 min_nodes_per_layer ~ max_nodes_per_layer 个分支节点，类型按 node_weights 抽取
    - 末层：1 个终局首领节点（combat，高难度）
    - 未访问节点默认 content_generated=False，进入时由 LLM 根据世界观动态渲染地名、风貌、事件与敌人
    """
    cfg = map_config or MapGenConfig(num_layers=max(3, min(8, num_layers)))
    total_layers = max(3, min(8, cfg.num_layers))
    min_per = max(1, min(4, cfg.min_nodes_per_layer))
    max_per = max(min_per, min(4, cfg.max_nodes_per_layer))
    strength = cfg.enemy_strength

    layers: list[list[MapNode]] = []
    letters = "ABCDEFGH"

    # 1. 生成各层节点骨架
    for layer_idx in range(total_layers):
        layer_nodes: list[MapNode] = []
        if layer_idx == 0 or layer_idx == total_layers - 1:
            count = 1
        else:
            count = random.randint(min_per, max_per)

        for slot in range(count):
            is_start = layer_idx == 0
            is_boss = layer_idx == total_layers - 1
            node_id = (
                "node_start"
                if is_start
                else ("node_boss" if is_boss else f"node_{layer_idx}_{slot}")
            )
            node_type = _pick_node_type(layer_idx, total_layers, cfg.node_weights)
            if is_start:
                difficulty = 0
                placeholder_name = "起点区域"
            elif is_boss:
                difficulty = max(6, min(25, int(round((14 + random.randint(0, 3)) * strength))))
                placeholder_name = "终局区域"
            else:
                base_diff = layer_idx * 4 + random.randint(0, 3)
                difficulty = max(2, min(22, int(round(base_diff * strength))))
                placeholder_name = f"未知区域 {layer_idx}{letters[slot]}"

            layer_nodes.append(
                MapNode(
                    node_id=node_id,
                    node_name=placeholder_name,
                    node_type=node_type,
                    description="",
                    difficulty=difficulty,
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
        random.choice(mid_nodes).node_type = NodeType.TOWN

    # 2. 层间连边（双向无向图，保证每个节点有前驱与后继、100% 连通且交叉最少）
    def _connect(a: MapNode, b: MapNode) -> None:
        if b.node_id not in a.neighbor_nodes:
            a.neighbor_nodes.append(b.node_id)
        if a.node_id not in b.neighbor_nodes:
            b.neighbor_nodes.append(a.node_id)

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
                if candidates and random.random() < 0.55:
                    _connect(node, next_layer[random.choice(candidates)])

        for j, nxt in enumerate(next_layer):
            if not any(nxt.node_id in prev.neighbor_nodes for prev in cur_layer):
                nearest_i = min(
                    len(cur_layer) - 1,
                    round(j * (len(cur_layer) - 1) / max(1, len(next_layer) - 1)),
                )
                _connect(cur_layer[nearest_i], nxt)

    # 3. 若剧本附带预设敌人则按强度缩放；否则留空，进入节点时由 LLM 结合世界观动态生成敌人与首领
    cloned_enemies: list[Entity] = [
        _scale_enemy_by_strength(e, strength) for e in (preset_enemies or [])
    ]
    if cloned_enemies:
        boss_enemy = max(cloned_enemies, key=lambda e: e.max_hp)
        layers[-1][0].enemy_ids = [boss_enemy.entity_id]

    all_nodes = [n for grp in layers for n in grp]
    return all_nodes, cloned_enemies, layers[0][0].node_id
