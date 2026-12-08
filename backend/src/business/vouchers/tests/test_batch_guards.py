"""整批门线：5000 条、2 秒、480 MiB，超限整批拒绝且无部分结果。"""
import time

import pytest

from src.business.vouchers import engine
from src.business.vouchers import (
    DEVIATION_PERCENT,
    MAX_BATCH_ROWS,
    MAX_ELAPSED_SECONDS,
    MAX_PEAK_MEMORY_MIB,
    BatchRejectedError,
    MONTH_IDS,
    run_batch,
)


def _feasible_month(month_id, deviation_percent, item_count):
    """构造满足全部不变量的单月大批量（窄转角超计划固定 7 件）。"""
    narrow_indexes = set(range(10))
    over_indexes = set(range(7))
    planned = [25.0] * item_count
    plan_total = round(sum(planned), 2)
    aggregate = round(plan_total * 1.08, 2)
    recalc_target = aggregate / (1.0 + deviation_percent / 100.0)
    regular_indexes = [i for i in range(item_count) if i not in over_indexes]
    scale = 0.9
    actual = [0.0] * item_count
    for i in regular_indexes:
        actual[i] = round(planned[i] * scale, 2)
    over_plan_total = sum(planned[i] for i in over_indexes)
    overshoot_total = recalc_target - sum(actual) - over_plan_total
    assert overshoot_total > 0
    per = round(overshoot_total / len(over_indexes), 2)
    for i in over_indexes:
        actual[i] = round(planned[i] + per, 2)
    sink = max(regular_indexes)  # 末件吸收舍入残差
    actual[sink] = round(actual[sink] + (recalc_target - sum(actual)), 2)
    return {
        "month_id": month_id,
        "deviation_percent": float(deviation_percent),
        "risk_rate": 0.08,
        "surplus_rate": 0.08,
        "rows": [
            {
                "item_id": f"{month_id}-T{i + 1:04d}",
                "month_id": month_id,
                "narrow_turn": i in narrow_indexes,
                "planned_minutes": planned[i],
                "actual_minutes": actual[i],
                "used_minutes": actual[i],
            }
            for i in range(item_count)
        ],
    }


def _batch(per_month):
    return [_feasible_month(m, d, per_month)
            for m, d in zip(MONTH_IDS, DEVIATION_PERCENT)]


def test_batch_at_exact_limit_is_accepted():
    assert MAX_BATCH_ROWS == 5000
    ledgers = run_batch(_batch(625))  # 8 × 625 = 5000
    assert sum(len(ledger.items) for ledger in ledgers) == 5000


def test_batch_over_row_limit_is_rejected_without_partial_results():
    requests = _batch(626)  # 8 × 626 = 5008
    total = sum(len(req["rows"]) for req in requests)
    assert total > MAX_BATCH_ROWS
    with pytest.raises(BatchRejectedError) as excinfo:
        run_batch(requests)
    assert excinfo.value.rows == total
    assert "整批拒绝" in str(excinfo.value)


def test_timeout_rejects_entire_batch(requests):
    calls = iter([0.0, 0.0, 0.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0])
    fake_clock = lambda: next(calls)  # 首批结算后时钟越过 2 秒门线
    with pytest.raises(BatchRejectedError, match="耗时"):
        run_batch(requests, max_elapsed=MAX_ELAPSED_SECONDS, clock=fake_clock)


def test_peak_memory_rejects_entire_batch(requests, monkeypatch):
    inflated = 500 * 1024 * 1024  # 500 MiB > 480 MiB
    monkeypatch.setattr(engine.tracemalloc, "get_traced_memory",
                        lambda: (0, inflated))
    with pytest.raises(BatchRejectedError, match="峰值内存") as excinfo:
        run_batch(requests, max_peak_mib=MAX_PEAK_MEMORY_MIB)
    assert excinfo.value.peak_mib > MAX_PEAK_MEMORY_MIB


def test_rejection_is_atomic_and_retryable(requests):
    calls = iter([0.0, 0.0, 0.0, 9.0, 9.0, 9.0, 9.0, 9.0, 9.0, 9.0, 9.0])
    with pytest.raises(BatchRejectedError):
        run_batch(requests, clock=lambda: next(calls))
    # 被拒后以正常时钟重新提交同一批，应完整成功，不留半成品状态。
    ledgers = run_batch(requests)
    assert len(ledgers) == 8


def test_full_5000_rows_under_two_seconds_and_480_mib():
    requests = _batch(625)
    assert sum(len(req["rows"]) for req in requests) == 5000
    engine.tracemalloc.start()
    started = time.perf_counter()
    ledgers = run_batch(requests)
    elapsed = time.perf_counter() - started
    _, peak = engine.tracemalloc.get_traced_memory()
    engine.tracemalloc.stop()
    assert len(ledgers) == 8
    assert elapsed <= MAX_ELAPSED_SECONDS, f"耗时 {elapsed:.3f}s 超过 2 秒门线"
    peak_mib = peak / (1024 * 1024)
    assert peak_mib <= MAX_PEAK_MEMORY_MIB, f"峰值内存 {peak_mib:.1f} MiB 超限"
