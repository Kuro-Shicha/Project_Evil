"""V0.2 Alpha 通用任务与结局规则服务（校验、地图绑定、可达性试跑与运行时判定）。

无 LLM 调用、无 DB 依赖的纯规则模块，便于静态校验、开局前重检、单测与复用。
"""

from __future__ import annotations

from collections import deque
from typing import Any

from app.core.models import MapNode
from app.core.scenario_models import (
    CONTINUE_BOSS_CHOICE_ID,
    RESERVED_EVENT_ID,
    ScenarioConfig,
    ScenarioEnding,
    ScenarioEvent,
)

MAX_SEARCH_STATES = 20_000


def _build_layer_map(
    nodes: list[MapNode], start_node_id: str
) -> dict[str, int]:
    node_map = {n.node_id: n for n in nodes}
    if any(n.layer > 0 for n in nodes):
        return {n.node_id: n.layer for n in nodes}
    depths: dict[str, int] = {start_node_id: 0}
    queue: deque[str] = deque([start_node_id])
    while queue:
        cur = queue.popleft()
        for nb in node_map[cur].neighbor_nodes:
            if nb in node_map and nb not in depths:
                depths[nb] = depths[cur] + 1
                queue.append(nb)
    return {n.node_id: depths.get(n.node_id, 0) for n in nodes}


def resolve_boss_node_id(
    nodes: list[MapNode],
    start_node_id: str,
) -> tuple[str | None, str | None]:
    """解析唯一终点节点 ID。返回 (boss_node_id, error_msg)。"""
    if not nodes:
        return None, "地图没有可用节点"
    explicit = [n for n in nodes if n.is_boss_node]
    if len(explicit) == 1:
        return explicit[0].node_id, None
    if len(explicit) > 1:
        return None, f"地图存在多个终点/首领节点：{sorted(n.node_id for n in explicit)}，请指定唯一终点"
    layer_map = _build_layer_map(nodes, start_node_id)
    max_layer = max(layer_map.values())
    top_nodes = [n for n in nodes if layer_map.get(n.node_id, 0) == max_layer]
    if len(top_nodes) == 1:
        return top_nodes[0].node_id, None
    return (
        None,
        f"终点层存在多个候选节点：{sorted(n.node_id for n in top_nodes)}，请在地图中标记唯一 is_boss_node",
    )


def compute_node_anchors(
    nodes: list[MapNode],
    start_node_id: str,
    boss_node_id: str,
) -> dict[str, set[str]]:
    """计算每个节点的动态语义锚点集合（start / first_middle / last_middle / before_final / node:<id>）。"""
    layer_map = _build_layer_map(nodes, start_node_id)
    start_layer = layer_map.get(start_node_id, 0)
    boss_layer = layer_map.get(boss_node_id, start_layer)
    middle_layers = sorted(
        {
            layer
            for n in nodes
            if (layer := layer_map.get(n.node_id, 0)) > start_layer and layer < boss_layer
        }
    )
    first_mid = middle_layers[0] if middle_layers else None
    last_mid = middle_layers[-1] if middle_layers else None

    result: dict[str, set[str]] = {}
    for n in nodes:
        anchors: set[str] = {f"node:{n.node_id}"}
        nl = layer_map.get(n.node_id, 0)
        if n.node_id == start_node_id:
            anchors.add("start")
        if first_mid is not None and nl == first_mid:
            anchors.add("first_middle")
        if last_mid is not None and nl == last_mid:
            anchors.add("last_middle")
        if n.node_id == boss_node_id:
            anchors.add("before_final")
        result[n.node_id] = anchors
    return result


def validate_scenario_on_map(
    scenario: ScenarioConfig,
    nodes: list[MapNode],
    start_node_id: str,
    *,
    is_dynamic_map: bool = False,
) -> dict[str, Any]:
    """
    在具体地图上执行结构绑定与状态空间可达性验证（无 LLM 调用）。

    返回结构：
    {
      "valid": bool,
      "unverified": bool,
      "errors": list[dict],        # [{"path": str, "message": str}]
      "warnings": list[str],
      "routes": list[dict],        # [{"ending_id": str, "ending_label": str, "trigger": str, "steps": list[str]}]
      "counterexamples": list[dict],
      "flag_sources": dict[str, list[str]],
    }
    """
    errors: list[dict[str, str]] = []
    warnings: list[str] = []
    node_map = {n.node_id: n for n in nodes}

    # 1. 标记来源映射（供编辑器定位无来源条件）
    flag_sources: dict[str, list[str]] = {f: [] for f in scenario.flags}
    for ev in scenario.events:
        for ch in ev.choices:
            for fl in ch.set_flags:
                flag_sources.setdefault(fl, []).append(f"{ev.id}.{ch.id}")

    for q in scenario.quests:
        for fl in q.all_of:
            if not flag_sources.get(fl):
                errors.append(
                    {
                        "path": f"scenario.quests.{q.id}.all_of",
                        "message": f"任务「{q.title}」依赖标记 {fl}，但没有任何事件选项设置该标记",
                    }
                )
    for end in scenario.endings:
        for fl in end.all_of:
            if not flag_sources.get(fl):
                errors.append(
                    {
                        "path": f"scenario.endings.{end.id}.all_of",
                        "message": f"结局「{end.label}」依赖标记 {fl}，但没有任何事件选项设置该标记",
                    }
                )

    # 2. 检查静态节点引用与动态地图兼容性
    if is_dynamic_map and scenario.uses_static_node_anchors:
        bad = [ev.id for ev in scenario.events if ev.anchor.startswith("node:")]
        errors.append(
            {
                "path": "scenario.events",
                "message": f"事件 {bad} 使用了固定节点锚点 node:<id>，无法与随机地图同时启用",
            }
        )

    if start_node_id not in node_map:
        errors.append(
            {"path": "start_node_id", "message": f"起点节点 {start_node_id} 不存在于地图中"}
        )
        return {
            "valid": False,
            "unverified": False,
            "errors": errors,
            "warnings": warnings,
            "routes": [],
            "counterexamples": [],
            "flag_sources": flag_sources,
        }

    boss_node_id, boss_err = resolve_boss_node_id(nodes, start_node_id)
    if boss_err or boss_node_id is None:
        errors.append({"path": "nodes", "message": boss_err or "无法确定终点节点"})
        return {
            "valid": False,
            "unverified": False,
            "errors": errors,
            "warnings": warnings,
            "routes": [],
            "counterexamples": [],
            "flag_sources": flag_sources,
        }

    # 3. 检查每个事件的锚点在当前地图是否能绑定到节点
    node_anchors = compute_node_anchors(nodes, start_node_id, boss_node_id)
    event_nodes: dict[str, set[str]] = {}
    for ev in scenario.events:
        matched = {
            nid for nid, anchs in node_anchors.items() if ev.anchor in anchs
        }
        if not matched:
            errors.append(
                {
                    "path": f"scenario.events.{ev.id}.anchor",
                    "message": f"事件「{ev.title}」的锚点 {ev.anchor} 在当前地图上找不到可绑定的节点",
                }
            )
        event_nodes[ev.id] = matched

    # 门锁提示：若路径存在上锁节点，提示结构验证仅作静态提示
    locked_nodes = [n.node_id for n in nodes if n.is_locked]
    if locked_nodes:
        warnings.append(
            f"地图包含上锁节点 {locked_nodes}，试跑假设玩家可按常规规则解开或绕过门锁"
        )

    if errors:
        return {
            "valid": False,
            "unverified": False,
            "errors": errors,
            "warnings": warnings,
            "routes": [],
            "counterexamples": [],
            "flag_sources": flag_sources,
        }

    # 4. 状态空间可达性验证（展开互斥选项，合并等价状态）
    # State = (node_id, resolved_event_mask, flags_mask)
    event_idx = {ev.id: idx for idx, ev in enumerate(scenario.events)}
    flag_idx = {fl: idx for idx, fl in enumerate(scenario.flags)}

    def _flags_satisfy(flags_mask: int, required: list[str]) -> bool:
        for fl in required:
            bit = 1 << flag_idx[fl]
            if not (flags_mask & bit):
                return False
        return True

    def _pending_event_indices(node_id: str, resolved_mask: int) -> list[int]:
        out: list[int] = []
        for idx, ev in enumerate(scenario.events):
            if (resolved_mask & (1 << idx)) == 0 and node_id in event_nodes[ev.id]:
                out.append(idx)
        return out

    start_state = (start_node_id, 0, 0)
    visited: set[tuple[str, int, int]] = {start_state}
    # 记录到达每个状态的简短步骤轨迹（用于示例路线与反例）
    state_trace: dict[tuple[str, int, int], list[str]] = {start_state: []}
    # 邻接表：state -> list[(next_state_or_ending, step_label)]
    adj: dict[tuple[str, int, int], list[tuple[tuple[str, int, int], str]]] = {}
    ending_hits: dict[str, list[str]] = {}
    terminal_states: set[tuple[str, int, int]] = set()
    # 特殊终局占位符：("__END__", ending_idx, 0)
    queue: deque[tuple[str, int, int]] = deque([start_state])
    unverified = False

    while queue:
        if len(visited) > MAX_SEARCH_STATES:
            unverified = True
            break
        st = queue.popleft()
        nid, res_mask, fl_mask = st
        cur_trace = state_trace[st]
        adj.setdefault(st, [])

        # 若当前节点存在未解决剧情事件，按模板顺序逐一展开互斥选择（处理完成前不能离开）
        pending_idxs = _pending_event_indices(nid, res_mask)
        if pending_idxs:
            ev_i = pending_idxs[0]
            ev = scenario.events[ev_i]
            for ch in ev.choices:
                next_fl = fl_mask
                for fl in ch.set_flags:
                    next_fl |= 1 << flag_idx[fl]
                nxt = (nid, res_mask | (1 << ev_i), next_fl)
                step_lbl = f"{ev.id}.{ch.id}"
                adj[st].append((nxt, step_lbl))
                if nxt not in visited:
                    visited.add(nxt)
                    state_trace[nxt] = [*cur_trace, step_lbl]
                    queue.append(nxt)
            continue

        # 若抵达终点且所有终点事件已完成，判定可用结局
        if nid == boss_node_id:
            for e_idx, end in enumerate(scenario.endings):
                if _flags_satisfy(fl_mask, end.all_of):
                    term = ("__END__", e_idx, 0)
                    step_lbl = (
                        f"$ending.{end.id}"
                        if end.trigger == "before_final"
                        else f"boss_cleared.{end.id}"
                    )
                    adj[st].append((term, step_lbl))
                    terminal_states.add(term)
                    if end.id not in ending_hits:
                        ending_hits[end.id] = [*cur_trace, step_lbl]
            continue

        # 非终点节点：沿着邻居推进（跳过已知纯死锁）
        node = node_map[nid]
        for nb_id in node.neighbor_nodes:
            if nb_id not in node_map:
                continue
            nxt = (nb_id, res_mask, fl_mask)
            step_lbl = f"move:{nb_id}"
            adj[st].append((nxt, step_lbl))
            if nxt not in visited:
                visited.add(nxt)
                state_trace[nxt] = [*cur_trace, step_lbl]
                queue.append(nxt)

    if unverified:
        errors.append(
            {
                "path": "scenario",
                "message": f"状态空间超过验证预算（{MAX_SEARCH_STATES}），结果标记为未验证，请精简事件或分支数量",
            }
        )
        return {
            "valid": False,
            "unverified": True,
            "errors": errors,
            "warnings": warnings,
            "routes": [],
            "counterexamples": [],
            "flag_sources": flag_sources,
        }

    # 反向 BFS 计算所有能到达任意结局的状态集合
    rev_adj: dict[tuple[str, int, int], list[tuple[str, int, int]]] = {}
    for src, edges in adj.items():
        for dst, _ in edges:
            rev_adj.setdefault(dst, []).append(src)

    can_finish: set[tuple[str, int, int]] = set(terminal_states)
    rqueue: deque[tuple[str, int, int]] = deque(terminal_states)
    while rqueue:
        cur = rqueue.popleft()
        for prev in rev_adj.get(cur, ()):
            if prev not in can_finish:
                can_finish.add(prev)
                rqueue.append(prev)

    # 检查 1：每个声明结局至少有一条可行路径
    for end in scenario.endings:
        if end.id not in ending_hits:
            errors.append(
                {
                    "path": f"scenario.endings.{end.id}",
                    "message": f"结局「{end.label}」({end.id}) 没有任何可达路径",
                }
            )

    # 检查 2：每个可达的非终局状态至少还有一条完成路径
    counterexamples: list[dict[str, Any]] = []
    dead_ends = [st for st in visited if st not in can_finish]
    if dead_ends:
        # 优先选取路径最短的死胡同状态作为反例
        dead_ends.sort(key=lambda s: len(state_trace.get(s, [])))
        sample = dead_ends[0]
        trace = state_trace.get(sample, [])
        choice_steps = [s for s in trace if not s.startswith("move:")]
        cause = choice_steps[-1] if choice_steps else (trace[-1] if trace else sample[0])
        msg = (
            f"选择 {cause} 后没有可达结局。请添加备选结局，或移除此选项"
            if choice_steps
            else f"从路径 {' → '.join(trace) or sample[0]} 出发没有可达结局"
        )
        errors.append({"path": "scenario.endings", "message": msg})
        counterexamples.append(
            {
                "node_id": sample[0],
                "cause": cause,
                "steps": trace,
                "message": msg,
            }
        )

    routes = [
        {
            "ending_id": end.id,
            "ending_label": end.label,
            "trigger": end.trigger,
            "steps": ending_hits[end.id],
        }
        for end in scenario.endings
        if end.id in ending_hits
    ]

    return {
        "valid": len(errors) == 0,
        "unverified": False,
        "errors": errors,
        "warnings": warnings,
        "routes": routes,
        "counterexamples": counterexamples,
        "flag_sources": flag_sources,
    }


def evaluate_quests(
    scenario: ScenarioConfig,
    flags: set[str],
    *,
    game_ended: bool = False,
) -> dict[str, str]:
    """根据当前标记集合计算每个任务状态：active / completed / missed。"""
    status_map: dict[str, str] = {}
    for q in scenario.quests:
        if all(f in flags for f in q.all_of):
            status_map[q.id] = "completed"
        elif game_ended:
            status_map[q.id] = "missed"
        else:
            status_map[q.id] = "active"
    return status_map


def eligible_endings(
    scenario: ScenarioConfig,
    flags: set[str],
    *,
    trigger: str | None = None,
) -> list[ScenarioEnding]:
    return [
        end
        for end in scenario.endings
        if (trigger is None or end.trigger == trigger)
        and all(f in flags for f in end.all_of)
    ]


def init_scenario_runtime(
    scenario: ScenarioConfig,
    nodes: list[MapNode],
    start_node_id: str,
) -> dict[str, Any]:
    """在开局时初始化冻结在 world.meta 中的场景运行时状态。"""
    boss_node_id, _ = resolve_boss_node_id(nodes, start_node_id)
    node_anchors = (
        compute_node_anchors(nodes, start_node_id, boss_node_id)
        if boss_node_id
        else {}
    )
    runtime: dict[str, Any] = {
        "flags": [],
        "choices": {},
        "quests": evaluate_quests(scenario, set()),
        "pending_event": None,
        "ending_id": None,
        "boss_node_id": boss_node_id,
        "node_anchors": {nid: sorted(anchs) for nid, anchs in node_anchors.items()},
        "boss_cleared_allowed": False,
        "final_choice_resolved": False,
    }
    sync_scenario_for_node(runtime, scenario, start_node_id)
    return runtime


def _build_pending_event_card(event: ScenarioEvent) -> dict[str, Any]:
    return {
        "event_id": event.id,
        "title": event.title,
        "description": event.description,
        "is_ending": False,
        "choices": [
            {
                "id": ch.id,
                "label": ch.label,
                "description": ch.description,
            }
            for ch in event.choices
        ],
    }


def _build_pending_ending_card(
    scenario: ScenarioConfig,
    runtime: dict[str, Any],
    flags: set[str],
) -> dict[str, Any] | None:
    before_final_opts = eligible_endings(scenario, flags, trigger="before_final")
    boss_auto_opts = eligible_endings(scenario, flags, trigger="boss_cleared")
    if not before_final_opts:
        return None
    choices: list[dict[str, str]] = [
        {
            "id": end.id,
            "label": end.label,
            "description": end.description,
        }
        for end in before_final_opts
    ]
    # 仅当存在当前条件满足且可达的 boss_cleared 结局时，才提供“继续挑战”
    if boss_auto_opts:
        choices.append(
            {
                "id": CONTINUE_BOSS_CHOICE_ID,
                "label": "继续挑战最终首领",
                "description": "暂不结算当前结局，进入最终战斗。",
            }
        )
    return {
        "event_id": RESERVED_EVENT_ID,
        "title": "终局抉择",
        "description": "你已抵达终点，请选择你的结局。",
        "is_ending": True,
        "choices": choices,
    }


def sync_scenario_for_node(
    runtime: dict[str, Any],
    scenario: ScenarioConfig,
    node_id: str,
) -> dict[str, Any] | None:
    """
    根据玩家当前所在节点与已完成事件，计算并更新 runtime.pending_event。
    严格遵守执行顺序：普通剧情事件（按模板顺序）→ 终点前主动结局选择（$ending）→ 必要时开启战斗。
    """
    if runtime.get("ending_id"):
        runtime["pending_event"] = None
        return None

    choices_done: dict[str, str] = runtime.get("choices") or {}
    flags = set(runtime.get("flags") or [])
    node_anchors = set((runtime.get("node_anchors") or {}).get(node_id) or [])

    for ev in scenario.events:
        if ev.id in choices_done:
            continue
        if ev.anchor in node_anchors:
            card = _build_pending_event_card(ev)
            runtime["pending_event"] = card
            return card

    is_boss = node_id == runtime.get("boss_node_id")
    if is_boss and not runtime.get("final_choice_resolved"):
        ending_card = _build_pending_ending_card(scenario, runtime, flags)
        if ending_card is not None:
            runtime["pending_event"] = ending_card
            return ending_card

    runtime["pending_event"] = None
    return None


def should_defer_boss_combat(
    runtime: dict[str, Any] | None,
    scenario: ScenarioConfig | None,
    node_id: str,
) -> bool:
    """进入终点节点时，若仍有未处理剧情事件或可用主动结局，则先不触发强制战斗。"""
    if runtime is None or scenario is None:
        return False
    if runtime.get("ending_id"):
        return True
    if node_id != runtime.get("boss_node_id"):
        return False
    if runtime.get("pending_event") is not None:
        return True
    return False


def has_eligible_boss_ending(
    runtime: dict[str, Any] | None,
    scenario: ScenarioConfig | None,
) -> ScenarioEnding | None:
    """清敌后检查是否存在满足条件的 boss_cleared 结局。"""
    if runtime is None or scenario is None:
        return None
    flags = set(runtime.get("flags") or [])
    matches = eligible_endings(scenario, flags, trigger="boss_cleared")
    return matches[0] if matches else None


def apply_scenario_choice(
    *,
    runtime: dict[str, Any],
    scenario: ScenarioConfig,
    current_node_id: str,
    event_id: str,
    choice_id: str,
) -> dict[str, Any]:
    """
    校验并执行一次声明式剧情选择或终局选择。
    返回 {"summary": str, "victory_now": bool, "ending": dict|None, "start_boss_combat": bool, "next_pending": dict|None}
    """
    if runtime.get("ending_id"):
        raise ValueError("本局已达成结局，不能再提交剧情选择")

    pending = runtime.get("pending_event")
    if not isinstance(pending, dict) or pending.get("event_id") != event_id:
        raise ValueError(f"当前没有待处理的剧情事件: {event_id}")

    flags = set(runtime.get("flags") or [])
    choices_done: dict[str, str] = dict(runtime.get("choices") or {})

    # 终局主动结局选择 ($ending)
    if event_id == RESERVED_EVENT_ID:
        if choice_id == CONTINUE_BOSS_CHOICE_ID:
            if not eligible_endings(scenario, flags, trigger="boss_cleared"):
                raise ValueError("当前不存在可达的清敌结局，无法继续挑战")
            runtime["final_choice_resolved"] = True
            runtime["pending_event"] = None
            runtime["boss_cleared_allowed"] = True
            return {
                "summary": "你决定暂不结算当前结局，继续面对最终挑战。",
                "victory_now": False,
                "ending": None,
                "start_boss_combat": True,
                "next_pending": None,
            }

        target_ending = next(
            (e for e in eligible_endings(scenario, flags, trigger="before_final") if e.id == choice_id),
            None,
        )
        if target_ending is None:
            raise ValueError(f"结局选项不可用或条件未满足: {choice_id}")

        runtime["ending_id"] = target_ending.id
        runtime["final_choice_resolved"] = True
        runtime["pending_event"] = None
        runtime["quests"] = evaluate_quests(scenario, flags, game_ended=True)
        return {
            "summary": f"达成结局「{target_ending.label}」"
            + (f"：{target_ending.description}" if target_ending.description else ""),
            "victory_now": True,
            "ending": target_ending.model_dump(mode="json"),
            "start_boss_combat": False,
            "next_pending": None,
        }

    # 普通互斥剧情事件选择
    target_ev = next((ev for ev in scenario.events if ev.id == event_id), None)
    if target_ev is None:
        raise ValueError(f"未找到剧情事件: {event_id}")
    if event_id in choices_done:
        raise ValueError(f"剧情事件 {event_id} 已经完成，不能重复选择")
    target_ch = next((ch for ch in target_ev.choices if ch.id == choice_id), None)
    if target_ch is None:
        raise ValueError(f"事件 {event_id} 中不存在选项: {choice_id}")

    choices_done[event_id] = choice_id
    for fl in target_ch.set_flags:
        flags.add(fl)

    runtime["choices"] = choices_done
    runtime["flags"] = sorted(flags)
    runtime["quests"] = evaluate_quests(scenario, flags, game_ended=False)
    next_pending = sync_scenario_for_node(runtime, scenario, current_node_id)

    start_boss_combat = (
        current_node_id == runtime.get("boss_node_id")
        and next_pending is None
        and not runtime.get("ending_id")
        and has_eligible_boss_ending(runtime, scenario) is not None
    )

    summary = f"【{target_ev.title}】选择了「{target_ch.label}」"
    if target_ch.description:
        summary += f"：{target_ch.description}"
    return {
        "summary": summary,
        "victory_now": False,
        "ending": None,
        "start_boss_combat": start_boss_combat,
        "next_pending": next_pending,
    }


def build_public_scenario_state(
    scenario: ScenarioConfig | None,
    runtime: dict[str, Any] | None,
    *,
    game_status: str = "playing",
) -> dict[str, Any] | None:
    """
    构建面向前端/玩家的公开任务与结局快照（严格过滤未触发条件、未解锁事件与内部标记定义）。
    """
    if scenario is None or runtime is None:
        return None

    flags = set(runtime.get("flags") or [])
    ended = game_status in ("victory", "defeat")
    quest_statuses = evaluate_quests(scenario, flags, game_ended=ended)
    choices_done: dict[str, str] = runtime.get("choices") or {}

    public_quests = [
        {
            "id": q.id,
            "title": q.title,
            "description": q.description,
            "status": quest_statuses.get(q.id, "active"),
        }
        for q in scenario.quests
    ]

    key_choices: list[dict[str, str]] = []
    for ev in scenario.events:
        picked_id = choices_done.get(ev.id)
        if not picked_id:
            continue
        picked = next((ch for ch in ev.choices if ch.id == picked_id), None)
        if picked is not None:
            key_choices.append(
                {
                    "event_id": ev.id,
                    "event_title": ev.title,
                    "choice_id": picked.id,
                    "choice_label": picked.label,
                }
            )

    ending_id = runtime.get("ending_id")
    final_ending = None
    if ending_id:
        end_obj = next((e for e in scenario.endings if e.id == ending_id), None)
        if end_obj is not None:
            final_ending = {
                "id": end_obj.id,
                "label": end_obj.label,
                "description": end_obj.description,
                "trigger": end_obj.trigger,
            }

    return {
        "schema_version": scenario.schema_version,
        "quests": public_quests,
        "pending_event": runtime.get("pending_event"),
        "final_ending": final_ending,
        "key_choices": key_choices,
    }
