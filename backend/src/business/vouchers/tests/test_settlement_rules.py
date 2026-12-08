"""单月结算规则：发券口径、合计口径、回算、用券余量与窄转角门线。"""
import pytest

from src.business.vouchers import (
    DEFAULT_RISK_RATE,
    DEFAULT_SURPLUS_RATE,
    VoucherError,
    settle_month,
)


def _rows(deviation_percent=5.0, month_id="2026-01"):
    """60 件：10 件窄转角、3 件超计划；实测汇总精确匹配申报偏差。"""
    planned = [(34.0 if index < 10 else 30.0) for index in range(60)]
    narrow_indexes = set(range(10))
    over_indexes = set(range(3))
    plan_total = round(sum(planned), 2)
    aggregate = round(plan_total * (1.0 + DEFAULT_RISK_RATE), 2)
    recalc_target = aggregate / (1.0 + deviation_percent / 100.0)
    regular_indexes = [i for i in range(60) if i not in over_indexes]
    # 普通件固定 92% 达成率，由此反解 3 件超计划件所需的总超量，
    # 保证仅这 3 件窄转角件越过计划线且实测汇总等于回算目标。
    regular_scale = 0.92
    regular_actual = sum(planned[i] * regular_scale for i in regular_indexes)
    over_plan_total = sum(planned[i] for i in over_indexes)
    over_total = recalc_target - regular_actual - over_plan_total
    assert over_total > 0
    per_overshoot = round(over_total / len(over_indexes), 2)
    actual = [0.0] * 60
    for i in regular_indexes:
        actual[i] = round(planned[i] * regular_scale, 2)
    for i in over_indexes:
        actual[i] = round(planned[i] + per_overshoot, 2)
    sink = max(regular_indexes)  # 吸收舍入残差，保持不超计划
    actual[sink] = round(actual[sink] + (recalc_target - sum(actual)), 2)
    assert actual[sink] < planned[sink]
    return [
        {
            "item_id": f"M-T{index + 1:02d}",
            "month_id": month_id,
            "narrow_turn": index in narrow_indexes,
            "planned_minutes": round(planned[index], 2),
            "actual_minutes": round(actual[index], 2),
            "used_minutes": round(actual[index], 2),
        }
        for index in range(60)
    ]


def test_issue_exactly_what_is_reported():
    ledger = settle_month("2026-01", _rows(5.0, "2026-01"), 5.0)
    assert ledger.reported_minutes == ledger.issued_minutes
    assert ledger.reported_minutes == round(ledger.aggregate_minutes)


def test_aggregate_equals_item_plans_plus_monthly_risk():
    ledger = settle_month("2026-02", _rows(5.0, "2026-02"), 5.0,
                          risk_rate=DEFAULT_RISK_RATE)
    plan_total = round(sum(item.planned_minutes for item in ledger.items), 2)
    assert ledger.plan_total_minutes == plan_total
    assert ledger.risk_minutes == round(plan_total * DEFAULT_RISK_RATE, 2)
    assert ledger.aggregate_minutes == round(plan_total + ledger.risk_minutes, 2)


def test_recalc_equals_sum_of_measured_minutes():
    rows = _rows(5.0, "2026-03")
    ledger = settle_month("2026-03", rows, 5.0)
    expected = round(sum(row["actual_minutes"] for row in rows), 2)
    assert ledger.recalc_minutes == expected
    assert round(sum(item.actual_minutes for item in ledger.items), 2) == expected


def test_actual_deviation_matches_requested():
    ledger = settle_month("2026-04", _rows(6.0, "2026-04"), 6.0)
    assert ledger.actual_deviation_percent == pytest.approx(6.0, abs=0.1)
    assert ledger.deviation_percent == 6.0


def test_surplus_ratio_constant_and_vouchers_remaining():
    ledgers = [
        settle_month(month, _rows(deviation, month), deviation,
                     surplus_rate=DEFAULT_SURPLUS_RATE)
        for month, deviation in zip(
            ("2026-01", "2026-02", "2026-03", "2026-04"),
            (4.1, 4.5, 3.7, 6.0),
        )
    ]
    ratios = {ledger.surplus_ratio for ledger in ledgers}
    assert len(ratios) == 1  # 余量同比例
    assert next(iter(ratios)) == pytest.approx(DEFAULT_SURPLUS_RATE, abs=0.005)
    for ledger in ledgers:
        assert ledger.surplus_minutes > 0       # 券月月剩
        assert ledger.vouchers_sufficient       # 用券不超签发
        assert ledger.used_minutes + ledger.surplus_minutes == \
            pytest.approx(ledger.issued_minutes, abs=0.02)
        for item in ledger.items:
            assert item.used_minutes <= item.actual_minutes + 1e-9


def test_narrow_over_plan_count_between_one_and_seven():
    ledger = settle_month("2026-05", _rows(5.0, "2026-05"), 5.0)
    assert 1 <= ledger.narrow_over_plan_count <= 7
    assert ledger.narrow_over_plan_count == 3


def test_reject_when_narrow_over_plan_outside_range():
    rows = _rows(5.0, "2026-06")
    # 把全部 10 件窄转角都改成超计划 → 超出 7 件上限。
    for row in rows[:10]:
        row["actual_minutes"] = row["planned_minutes"] + 20.0
        row["used_minutes"] = row["actual_minutes"]
    with pytest.raises(VoucherError, match="窄转角超计划件数"):
        settle_month("2026-06", rows, 5.0)


def test_reject_deviation_mismatch():
    # 构造实测使实际偏差明显偏离申报值。
    rows = _rows(5.0, "2026-07")
    with pytest.raises(VoucherError, match="实际偏差"):
        settle_month("2026-07", rows, 15.0)


def test_reject_duplicate_or_foreign_item_ids():
    rows = _rows(5.0, "2026-08")
    rows[1]["item_id"] = rows[0]["item_id"]
    with pytest.raises(VoucherError, match="item_id 重复"):
        settle_month("2026-08", rows, 5.0)
    rows[1]["item_id"] = "M-T02"
    rows[1]["month_id"] = "2025-12"
    with pytest.raises(VoucherError, match="月份归属"):
        settle_month("2026-01", rows, 5.0)


def test_reject_invalid_numeric_cells():
    rows = _rows(5.0, "2026-01")
    rows[0]["planned_minutes"] = 0
    with pytest.raises(VoucherError, match="planned_minutes"):
        settle_month("2026-01", rows, 5.0)
    rows[0]["planned_minutes"] = 30.0
    rows[0]["narrow_turn"] = "yes"
    with pytest.raises(VoucherError, match="narrow_turn"):
        settle_month("2026-01", rows, 5.0)


def test_reject_unknown_month():
    with pytest.raises(VoucherError, match="未知月份"):
        settle_month("2025-12", _rows(), 5.0)


def test_reject_usage_target_above_measured_pool():
    # surplus_rate 过低 → 用券目标超过实测汇总，无法保持余量比例。
    with pytest.raises(VoucherError, match="用券目标"):
        settle_month("2026-01", _rows(7.0, "2026-01"), 7.0, surplus_rate=0.01)


def test_sorting_makes_input_order_irrelevant():
    rows = _rows(5.0, "2026-01")
    first = settle_month("2026-01", rows, 5.0)
    shuffled = list(reversed(rows))
    second = settle_month("2026-01", shuffled, 5.0)
    assert first == second
