"""实体状态、冷却、心智压力临界、移动锁与胜负元信息等纯规则函数。"""

from collections.abc import Callable
from typing import Any

from app.core.dice import CheckOutcome, roll_check
from app.core.models import (
    Entity,
    EventType,
    MapNode,
    StatusEffect,
    VALID_ATTRS,
)


def ensure_game_active(world: dict[str, Any], player: Entity) -> None:
    """校验对局尚未终结且玩家存活，否则抛出 ValueError。"""
    status = (world.get("meta") or {}).get("game_status", "playing")
    if status == "victory":
        raise ValueError("本局已经通关胜利！可以查看结算战绩或开启新局")
    if not player.is_alive or status == "defeat":
        raise ValueError(f"{player.name}已死亡，无法继续行动")


def apply_status_effect(entity: Entity, effect: StatusEffect, max_effects: int = 4) -> None:
    """施加或刷新同名状态效果（防止无限叠加），并限制同时生效数量。"""
    filtered = [ef for ef in entity.status_effects if ef.name != effect.name]
    filtered.append(effect)
    if len(filtered) > max_effects:
        permanent = [ef for ef in filtered if ef.duration < 0]
        temp = [ef for ef in filtered if ef.duration >= 0]
        keep_temp = max(1, max_effects - len(permanent))
        filtered = permanent + temp[-keep_temp:]
    entity.status_effects = filtered


def tick_status_effects(entity: Entity, skip_names: set[str] | None = None) -> None:
    """回合结束时递减临时状态持续回合数，归零自动清除（duration == -1 表示永久）。"""
    skip = skip_names or set()
    remaining: list[StatusEffect] = []
    for ef in entity.status_effects:
        if ef.duration < 0 or ef.name in skip:
            remaining.append(ef)
            continue
        next_dur = ef.duration - 1
        if next_dur > 0:
            remaining.append(ef.model_copy(update={"duration": next_dur}))
    entity.status_effects = remaining


def cleanse_first_negative_status(entity: Entity) -> str | None:
    """驱散实体身上的第一个负面状态并返回其名称。"""
    neg_idx = next(
        (
            idx
            for idx, ef in enumerate(entity.status_effects)
            if any(v < 0 for v in ef.modifier.values())
        ),
        None,
    )
    if neg_idx is not None:
        return entity.status_effects.pop(neg_idx).name
    return None


def tick_skill_cooldowns(entity: Entity, skip_skill_id: str | None = None) -> None:
    """回合结束时令所有技能冷却 -1（跳过本回合刚刚施放的技能）。"""
    for sk in entity.skills:
        if skip_skill_id and sk.skill_id == skip_skill_id:
            continue
        if sk.current_cooldown > 0:
            sk.current_cooldown = max(0, sk.current_cooldown - 1)


def reset_combat_skill_state(entity: Entity) -> None:
    """战斗结束时重置所有技能冷却、连携记录与快速道具额度。"""
    for sk in entity.skills:
        sk.current_cooldown = 0
    entity.last_skill_id = None
    entity.combat_item_used_this_turn = False


def check_stress_threshold(
    player: Entity,
    *,
    roll_fn: Callable[..., dict[str, Any]] = roll_check,
) -> dict[str, Any] | None:
    """压力达到上限时触发意志临界检定：大成功→顿悟（强力增益+清压），否则→崩溃（全属性减益）。"""
    if not player.is_player or not player.is_alive or player.stress < player.max_stress:
        return None
    will_val = player.get_effective_attributes().will
    res = roll_fn(will_val, extra_dice=player.extra_dice, difficulty=5)
    outcome = res["outcome"]
    if outcome == CheckOutcome.CRITICAL_SUCCESS:
        player.stress = 0
        player.mp = player.max_mp
        buff = StatusEffect(
            name="顿悟",
            modifier={a: 10 for a in VALID_ATTRS},
            duration=3,
        )
        apply_status_effect(player, buff)
        return {
            "kind": "virtue",
            "status_name": "顿悟",
            "summary": "心智突破极限！触发「顿悟」：全属性 +10（3回合）、MP 回满、压力清零！",
            "roll": {
                **res,
                "actor_name": f"{player.name}(心智检定)",
                "attr_name": "will",
                "outcome": outcome.value,
            },
        }
    player.stress = 70
    debuff = StatusEffect(
        name="崩溃",
        modifier={a: -8 for a in VALID_ATTRS},
        duration=3,
    )
    apply_status_effect(player, debuff)
    return {
        "kind": "affliction",
        "status_name": "崩溃",
        "summary": "压力过载！陷入「崩溃」：全属性 -8（3回合），压力回落至 70。",
        "roll": {
            **res,
            "actor_name": f"{player.name}(心智检定)",
            "attr_name": "will",
            "outcome": outcome.value,
        },
    }


def determine_risk_level(event_type: EventType, difficulty: int) -> str:
    """由规则引擎根据事件类型与节点难度确定性裁定风险等级，不信任 LLM 传入的低风险参数。"""
    if event_type == EventType.REST:
        return "low"
    if event_type == EventType.COMBAT:
        return "high" if difficulty >= 10 else "medium"
    if difficulty >= 10:
        return "high"
    if difficulty >= 5:
        return "medium"
    return "low"


def get_move_lock_reason(
    current_node: MapNode, all_entities: dict[str, Entity]
) -> str | None:
    """检查当前节点的随机事件是否已结束，未结束前禁止离开该节点。"""
    if current_node.event_resolved:
        return None
    evt = current_node.active_event
    if evt is None:
        return None
    if evt.event_type == EventType.COMBAT:
        alive_enemies = [
            all_entities[eid].name
            for eid in current_node.enemy_ids
            if eid in all_entities and all_entities[eid].is_alive
        ]
        if alive_enemies:
            return (
                f"【{current_node.node_name}】的随机战斗事件尚未结束"
                f"（存活敌人：{'、'.join(alive_enemies)}），击败前无法离开"
            )
        return None
    return f"【{current_node.node_name}】的随机事件「{evt.title}」尚未结束，必须先处理完才能离开"


def build_updated_meta(
    world: dict[str, Any], player: Entity, victory_now: bool
) -> dict[str, Any]:
    """根据玩家生死与通关判定生成更新后的 world.meta。"""
    updated_meta = dict(world.get("meta") or {})
    if not player.is_alive:
        updated_meta["game_status"] = "defeat"
    elif victory_now:
        updated_meta["game_status"] = "victory"
    return updated_meta


def append_victory_event(
    events_to_append: list[tuple[int, str, dict[str, Any]]],
    version: int,
    victory_now: bool,
    player: Entity,
    current_node: MapNode,
    updated_meta: dict[str, Any],
) -> int:
    """若本回合达成通关，则递增版本号并追加 game_victory 事件。"""
    if victory_now:
        version += 1
        events_to_append.append(
            (
                version,
                "game_victory",
                {
                    "player_id": player.entity_id,
                    "boss_node_id": current_node.node_id,
                    "goal": updated_meta.get("goal", ""),
                },
            )
        )
    return version
