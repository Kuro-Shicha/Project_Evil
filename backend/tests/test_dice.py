import random
import pytest

from app.core.dice import (
    CheckOutcome,
    combo_all_same,
    combo_sequence,
    roll_check,
)


class FixedRandom(random.Random):
    def __init__(self, values: list[int]):
        super().__init__()
        self._iter = iter(values)

    def randint(self, a: int, b: int) -> int:
        return next(self._iter)


def test_combo_rules():
    same = combo_all_same([4, 4, 4])
    assert same is not None
    assert same.name == "all_same"
    assert same.bonus == 3
    assert combo_all_same([4]) is None

    seq = combo_sequence([5, 3, 4])
    assert seq is not None
    assert seq.name == "sequence"
    assert seq.bonus == 5
    assert combo_sequence([1, 2, 4]) is None


def test_roll_check_outcomes():
    # 99~100 强制大失败（即使属性高、额外骰大）
    res_cf = roll_check(80, extra_dice=[8, 8], difficulty=0, rng=FixedRandom([100, 8, 8]))
    assert res_cf["outcome"] == CheckOutcome.CRITICAL_FAILURE

    # 1~5 大成功
    res_cs = roll_check(40, extra_dice=[], difficulty=10, rng=FixedRandom([3]))
    assert res_cs["outcome"] == CheckOutcome.CRITICAL_SUCCESS

    # 精确等于属性为艰难成功
    res_hs = roll_check(50, extra_dice=[], difficulty=0, rng=FixedRandom([50]))
    assert res_hs["outcome"] == CheckOutcome.HARD_SUCCESS

    # 小于属性且大于属性一半为普通成功
    res_ok = roll_check(50, extra_dice=[], difficulty=0, rng=FixedRandom([40]))
    assert res_ok["outcome"] == CheckOutcome.SUCCESS


def test_roll_check_validation():
    with pytest.raises(ValueError):
        roll_check(101)
    with pytest.raises(ValueError):
        roll_check(50, extra_dice=[4, 4, 4, 4, 4, 4])
    with pytest.raises(ValueError):
        roll_check(50, extra_dice=[1])
