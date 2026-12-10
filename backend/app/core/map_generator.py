import random

from app.core.models import Entity, MapNode, NodeType


def _pick_node_type(layer: int, num_layers: int) -> NodeType:
    """按深度层级分配节点类型（节点类型仅决定到达后的随机事件概率）"""
    if layer == 0:
        return NodeType.TOWN
    if layer == num_layers - 1:
        return NodeType.COMBAT
    if layer == 1:
        return random.choices(
            [NodeType.EVENT, NodeType.COMBAT, NodeType.TOWN],
            weights=[0.50, 0.35, 0.15],
            k=1,
        )[0]
    if layer == num_layers - 2:
        return random.choices(
            [NodeType.COMBAT, NodeType.EVENT, NodeType.TOWN],
            weights=[0.55, 0.35, 0.10],
            k=1,
        )[0]
    return random.choices(
        [NodeType.EVENT, NodeType.COMBAT, NodeType.TOWN],
        weights=[0.42, 0.43, 0.15],
        k=1,
    )[0]


def generate_layered_map_skeleton(
    preset_enemies: list[Entity] | None = None,
    num_layers: int = 5,
) -> tuple[list[MapNode], list[Entity], str]:
    """
    开局确定性生成分层随机地图骨架（0 Token、100% 连通、难度逐层递增）：
    - 第 0 层：1 个起点节点（town，难度 0）
    - 第 1 ~ num_layers-2 层：每层 2~3 个分支节点，确保中段至少有 1 个 town 休整概率节点
    - 末层：1 个终局首领节点（combat，高难度，优先绑定剧本中生命值最高的预设首领）
    - 未访问节点默认 content_generated=False，进入时再由 LLM 懒渲染具体地名与风貌
    """
    num_layers = max(3, num_layers)
    layers: list[list[MapNode]] = []
    letters = "ABCDEFGH"

    # 1. 生成各层节点骨架
    for layer_idx in range(num_layers):
        layer_nodes: list[MapNode] = []
        if layer_idx == 0:
            count = 1
        elif layer_idx == num_layers - 1:
            count = 1
        else:
            count = random.choice([2, 3])

        for slot in range(count):
            is_start = layer_idx == 0
            is_boss = layer_idx == num_layers - 1
            node_id = "node_start" if is_start else ("node_boss" if is_boss else f"node_{layer_idx}_{slot}")
            node_type = _pick_node_type(layer_idx, num_layers)
            if is_start:
                difficulty = 0
                placeholder_name = "起点区域"
            elif is_boss:
                difficulty = 14 + random.randint(0, 3)
                placeholder_name = "终局区域"
            else:
                difficulty = layer_idx * 4 + random.randint(0, 3)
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

    # 保证中间层至少存在一个高休整概率的城镇/营地型节点，优化探索节奏
    mid_nodes = [n for grp in layers[1:-1] for n in grp]
    if mid_nodes and not any(n.node_type == NodeType.TOWN for n in mid_nodes):
        random.choice(mid_nodes).node_type = NodeType.TOWN

    # 2. 层间连边（双向无向图，保证每个节点有前驱与后继、100% 连通且交叉最少）
    def _connect(a: MapNode, b: MapNode) -> None:
        if b.node_id not in a.neighbor_nodes:
            a.neighbor_nodes.append(b.node_id)
        if a.node_id not in b.neighbor_nodes:
            b.neighbor_nodes.append(a.node_id)

    for layer_idx in range(num_layers - 1):
        cur_layer = layers[layer_idx]
        next_layer = layers[layer_idx + 1]

        # 每个当前层节点至少连向下一层对应的 1 个节点，并有概率额外分叉 1 条邻近边
        for i, node in enumerate(cur_layer):
            mapped = round(i * (len(next_layer) - 1) / max(1, len(cur_layer) - 1)) if len(cur_layer) > 1 else 0
            if len(cur_layer) == 1:
                # 起点连接第 1 层全部节点，开局即有路线抉择
                for nxt in next_layer:
                    _connect(node, nxt)
            else:
                _connect(node, next_layer[mapped])
                # 50% 概率连向相邻槽位形成策略分叉
                candidates = [idx for idx in (mapped - 1, mapped + 1) if 0 <= idx < len(next_layer)]
                if candidates and random.random() < 0.55:
                    _connect(node, next_layer[random.choice(candidates)])

        # 兜底：确保下一层的每个节点至少有 1 条来自当前层的连线
        for j, nxt in enumerate(next_layer):
            if not any(nxt.node_id in prev.neighbor_nodes for prev in cur_layer):
                nearest_i = min(len(cur_layer) - 1, round(j * (len(cur_layer) - 1) / max(1, len(next_layer) - 1)))
                _connect(cur_layer[nearest_i], nxt)

    # 3. 将剧本预设敌人池中的最强首领绑定到终局节点（其余预设敌人仍存入实体池备用）
    cloned_enemies: list[Entity] = [e.model_copy(deep=True) for e in (preset_enemies or [])]
    if cloned_enemies:
        boss_enemy = max(cloned_enemies, key=lambda e: e.max_hp)
        layers[-1][0].enemy_ids = [boss_enemy.entity_id]

    all_nodes = [n for grp in layers for n in grp]
    return all_nodes, cloned_enemies, layers[0][0].node_id
