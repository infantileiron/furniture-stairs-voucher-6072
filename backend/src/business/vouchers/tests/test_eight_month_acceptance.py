"""八个月端到端验收：整批跑通后逐条对照需求口径。"""
import json

import pytest

from src.business.vouchers import (
    DEVIATION_PERCENT,
    ITEMS_PER_MONTH,
    MONTH_IDS,
    ledger_to_dict,
    mean_absolute_deviation,
    run_batch,
)


def test_full_eight_month_batch(requests):
    ledgers = run_batch(requests)
    assert len(ledgers) == 8
    assert [ledger.month_id for ledger in ledgers] == list(MONTH_IDS)
    total_rows = 0
    for ledger, requested_dev in zip(ledgers, DEVIATION_PERCENT):
        total_rows += len(ledger.items)
        assert len(ledger.items) == ITEMS_PER_MONTH
        # 报多少发多少。
        assert ledger.issued_minutes == ledger.reported_minutes
        # 合计 = 逐件计划汇总 + 整月风险。
        assert ledger.aggregate_minutes == pytest.approx(
            ledger.plan_total_minutes + ledger.risk_minutes, abs=0.011)
        # 合计对照回算偏差与申报序列一致（容差 0.1 个百分点）。
        assert ledger.actual_deviation_percent == pytest.approx(requested_dev, abs=0.1)
        # 券月月剩、余量同比例。
        assert ledger.surplus_minutes > 0
        # 窄转角超计划每月 1–7 件。
        assert 1 <= ledger.narrow_over_plan_count <= 7
    assert total_rows == 8 * ITEMS_PER_MONTH


def test_surplus_ratio_identical_across_months(requests):
    ledgers = run_batch(requests)
    ratios = {ledger.surplus_ratio for ledger in ledgers}
    assert len(ratios) == 1


def test_at_least_six_of_eight_months_have_sufficient_vouchers(requests):
    ledgers = run_batch(requests)
    sufficient = sum(1 for ledger in ledgers if ledger.vouchers_sufficient)
    assert sufficient >= 6
    # 当前画像下八个月全部够用。
    assert sufficient == 8


def test_mean_deviation_under_three_percent(requests):
    ledgers = run_batch(requests)
    observed = tuple(ledger.actual_deviation_percent for ledger in ledgers)
    assert mean_absolute_deviation(observed) <= 3.0


def test_serialized_dict_is_json_safe_and_complete(requests):
    ledgers = run_batch(requests)
    payload = [ledger_to_dict(ledger) for ledger in ledgers]
    encoded = json.dumps(payload, ensure_ascii=False)
    decoded = json.loads(encoded)
    assert len(decoded) == 8
    first = decoded[0]
    for key in ("month_id", "reported_minutes", "issued_minutes",
                "plan_total_minutes", "risk_minutes", "aggregate_minutes",
                "recalc_minutes", "used_minutes", "surplus_minutes",
                "surplus_ratio", "vouchers_sufficient", "narrow_over_plan",
                "actual_deviation_percent", "items"):
        assert key in first
    assert len(first["items"]) == ITEMS_PER_MONTH
