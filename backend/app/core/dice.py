# 骰子机制 -- The dice mechanism
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, unique
import random


@unique
class CheckOutcome(Enum):
    """骰子检查结果"""

    CRITICAL_SUCCESS = "critical_success"  # 大成功
    SUCCESS = "success"                    # 成功
    HARD_SUCCESS = "hard_success"          # 艰难成功
    FAILURE = "failure"                    # 失败
    CRITICAL_FAILURE = "critical_failure"  # 大失败


@dataclass(frozen=True)
class ComboResult:
    #单个特殊组合的命中结果
    name: str
    bonus: int


ComboRule = Callable[[list[int]], ComboResult | None]


def combo_all_same(extra_rolls: list[int]) -> ComboResult | None:
    #全部为同一点数（至少 2 颗）：减免点数 = 额外骰子总数
    if len(extra_rolls) >= 2 and len(set(extra_rolls)) == 1:
        return ComboResult(name="all_same", bonus=len(extra_rolls))
    return None


def combo_sequence(extra_rolls: list[int]) -> ComboResult | None:
    #三个以上点数连续（顺子）：减免点数 = 全部额外骰子中的最大点数
    unique_sorted = sorted(set(extra_rolls))
    if len(unique_sorted) < 3:
        return None

    run = 1
    max_run = 1
    for i in range(len(unique_sorted) - 1):
        if unique_sorted[i] + 1 == unique_sorted[i + 1]:
            run += 1
            max_run = max(max_run, run)
        else:
            run = 1

    if max_run >= 3:
        return ComboResult(name="sequence", bonus=max(extra_rolls))
    return None


# 规则注册表：新增组合在此追加函数--here to add new combo rules
COMBO_RULES: list[ComboRule] = [
    combo_all_same,
    combo_sequence,
]


def evaluate_combos(
    extra_rolls: list[int],
    rules: list[ComboRule] = COMBO_RULES,
) -> list[ComboResult]:
    """依次匹配所有已注册的特殊组合规则"""
    if not extra_rolls:
        return []
    matched: list[ComboResult] = []
    for rule in rules:
        res = rule(extra_rolls)
        if res is not None:
            matched.append(res)
    return matched


def roll_check(
    attr_value: int,
    extra_dice: list[int] | None = None,
    difficulty: int = 0,
    rng: random.Random | None = None,
) -> dict:
    """
    执行骰子判定
    :param attr_value: 目标属性值 (0-100)
    :param extra_dice: 额外骰子面数列表，如 [6, 6, 8]（最多 5 颗）
    :param difficulty: 节点/事件难度修正
    :param rng: 可选随机数生成器（用于单元测试固定结果）
    :return: 结构化判定结果字典
    """
    dice_list = extra_dice or []
    if not (0 <= attr_value <= 100):
        raise ValueError("属性值必须在 0 到 100 之间")
    if len(dice_list) > 5:
        raise ValueError("额外骰子数量不能超过 5 个")
    if any(faces < 2 for faces in dice_list):
        raise ValueError("骰子面数必须大于等于 2")

    roller = rng or random.Random()

    # 1. 基础 1d100 投掷
    base_roll = roller.randint(1, 100)

    # 2. 额外骰子投掷
    extra_rolls = [roller.randint(1, faces) for faces in dice_list]

    # 3. 特殊组合修正
    combos = evaluate_combos(extra_rolls)
    combo_bonus = sum(c.bonus for c in combos)

    # 4. 最终点数（最低为 0）
    final_value = max(0, base_roll + difficulty - sum(extra_rolls) - combo_bonus)

    # 5. 五档判定（注意优先级：原骰 99~100 强制大失败优先）
    if base_roll >= 99:
        outcome = CheckOutcome.CRITICAL_FAILURE
    elif base_roll <= 5 or final_value <= attr_value // 2:
        outcome = CheckOutcome.CRITICAL_SUCCESS
    elif final_value >= attr_value * 2:
        outcome = CheckOutcome.CRITICAL_FAILURE
    elif final_value < attr_value:
        outcome = CheckOutcome.SUCCESS
    elif final_value == attr_value:
        outcome = CheckOutcome.HARD_SUCCESS
    else:
        outcome = CheckOutcome.FAILURE

    return {
        "attr_value": attr_value,
        "difficulty": difficulty,
        "base_roll": base_roll,
        "extra_dice": dice_list,
        "extra_rolls": extra_rolls,
        "combos": [{"name": c.name, "bonus": c.bonus} for c in combos],
        "combo_bonus": combo_bonus,
        "final_value": final_value,
        "outcome": outcome,
    }


