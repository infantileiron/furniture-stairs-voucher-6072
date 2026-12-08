"""台账生成器画像：八个独立月份、每月六十件、偏差序列与窄转角超计划。"""
from src.business.vouchers import (
    DEVIATION_PERCENT,
    ITEMS_PER_MONTH,
    MONTH_IDS,
    assert_profile,
    build_requests,
    mean_absolute_deviation,
)
from src.business.vouchers.ledger import NARROW_TOTAL_MAX, NARROW_TOTAL_MIN


def test_eight_independent_months_with_sixty_items_each(requests):
    assert len(requests) == 8
    assert [req["month_id"] for req in requests] == list(MONTH_IDS)
    for req in requests:
        assert len(req["rows"]) == ITEMS_PER_MONTH == 60
        ids = [row["item_id"] for row in req["rows"]]
        assert len(set(ids)) == 60  # 唯一 case/item 标识
        assert all(row["month_id"] == req["month_id"] for row in req["rows"])


def test_declaration_recalc_usage_measurement_all_present(requests):
    for req in requests:
        for row in req["rows"]:
            # 申报（月度）、回算（实测汇总）、用券、逐件实测四类数据齐全。
            assert req["deviation_percent"] > 0
            assert row["planned_minutes"] > 0
            assert row["actual_minutes"] > 0
            assert row["used_minutes"] > 0
            assert type(row["narrow_turn"]) is bool


def test_deviation_sequence_matches_spec(requests):
    assert tuple(req["deviation_percent"] for req in requests) == DEVIATION_PERCENT
    assert DEVIATION_PERCENT == (4.1, 4.5, 3.7, 6.0, 7.0, 4.9, 6.0, 5.4)


def test_mean_deviation_within_three_percent():
    # 「合计对照回算的平均偏差不过 3%」
    assert mean_absolute_deviation(DEVIATION_PERCENT) <= 3.0


def test_narrow_turn_over_plan_one_to_seven_per_month(requests):
    for req in requests:
        narrow = [row for row in req["rows"] if row["narrow_turn"]]
        assert NARROW_TOTAL_MIN <= len(narrow) <= NARROW_TOTAL_MAX
        over = [row for row in narrow if row["actual_minutes"] > row["planned_minutes"]]
        assert 1 <= len(over) <= 7
        # 超计划只允许发生在窄转角件上。
        for row in req["rows"]:
            if not row["narrow_turn"]:
                assert row["actual_minutes"] <= row["planned_minutes"]


def test_profile_self_check_passes(requests):
    assert_profile(requests)  # 不抛异常即通过


def test_generator_is_deterministic():
    first = build_requests()
    second = build_requests()
    assert first == second
