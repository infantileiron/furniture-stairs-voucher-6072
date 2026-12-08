"""并发提交与失败重试：合计与逐件计划必须与单独运行完全一致。"""
from concurrent.futures import ThreadPoolExecutor

from src.business.vouchers import IdempotentSettlement, settle_month


def test_retry_returns_identical_ledger(requests, settlement):
    request = requests[0]
    baseline = settle_month(request["month_id"], request["rows"],
                            request["deviation_percent"],
                            risk_rate=request["risk_rate"],
                            surplus_rate=request["surplus_rate"])
    # 首次调用写入缓存，之后 5 次重试全部命中，返回与单独运行一致的台账。
    first = settlement.settle(
        request["month_id"], request["rows"], request["deviation_percent"],
        risk_rate=request["risk_rate"], surplus_rate=request["surplus_rate"])
    assert first == baseline
    for _ in range(5):  # 模拟失败后的重复重试
        retry = settlement.settle(
            request["month_id"], request["rows"], request["deviation_percent"],
            risk_rate=request["risk_rate"], surplus_rate=request["surplus_rate"])
        assert retry == baseline
    assert settlement.hits == 5


def test_concurrent_submissions_collapse_to_one_result(requests, settlement):
    request = requests[2]
    baseline = settle_month(request["month_id"], request["rows"],
                            request["deviation_percent"],
                            risk_rate=request["risk_rate"],
                            surplus_rate=request["surplus_rate"])
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(
            lambda _: settlement.settle(
                request["month_id"], request["rows"], request["deviation_percent"],
                risk_rate=request["risk_rate"], surplus_rate=request["surplus_rate"]),
            range(32),
        ))
    assert all(result == baseline for result in results)
    # 同一请求键只缓存一份台账。
    assert len(settlement._cache) == 1


def test_concurrent_different_months_are_independent(requests, settlement):
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(
            lambda req: settlement.settle(
                req["month_id"], req["rows"], req["deviation_percent"],
                risk_rate=req["risk_rate"], surplus_rate=req["surplus_rate"]),
            requests,
        ))
    assert [ledger.month_id for ledger in results] == [req["month_id"] for req in requests]
    assert len(settlement._cache) == 8
    for ledger, request in zip(results, requests):
        standalone = settle_month(
            request["month_id"], request["rows"], request["deviation_percent"],
            risk_rate=request["risk_rate"], surplus_rate=request["surplus_rate"])
        assert ledger == standalone  # 并发结果 == 单独运行结果


def test_request_key_stable_under_row_reordering(requests):
    request = requests[0]
    key_a = IdempotentSettlement.request_key(
        request["month_id"], request["rows"], request["deviation_percent"],
        request["risk_rate"], request["surplus_rate"])
    key_b = IdempotentSettlement.request_key(
        request["month_id"], list(reversed(request["rows"])),
        request["deviation_percent"], request["risk_rate"], request["surplus_rate"])
    assert key_a == key_b


def test_request_key_changes_when_input_changes(requests):
    request = requests[0]
    base = IdempotentSettlement.request_key(
        request["month_id"], request["rows"], request["deviation_percent"],
        request["risk_rate"], request["surplus_rate"])
    changed = [dict(row) for row in request["rows"]]
    changed[0]["planned_minutes"] += 1.0
    other = IdempotentSettlement.request_key(
        request["month_id"], changed, request["deviation_percent"],
        request["risk_rate"], request["surplus_rate"])
    assert base != other
