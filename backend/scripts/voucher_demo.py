"""八个月整月人分钟发券结算演示。

用法（在 backend/ 目录下）::

    python -m scripts.voucher_demo            # 控制台摘要
    python -m scripts.voucher_demo --json     # 完整 JSON 台账

演示数据由 :mod:`src.business.vouchers.ledger` 确定性生成，
八个月的申报、回算、用券、实测与门线结论可逐字段复现。
"""
from __future__ import annotations

import argparse
import json

from src.business.vouchers import (
    DEVIATION_PERCENT,
    assert_profile,
    build_requests,
    ledger_to_dict,
    mean_absolute_deviation,
    run_batch,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="整月人分钟发券结算演示")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON 台账")
    args = parser.parse_args()

    requests = build_requests()
    assert_profile(requests)
    ledgers = run_batch(requests)

    if args.json:
        print(json.dumps([ledger_to_dict(ledger) for ledger in ledgers],
                         ensure_ascii=False, indent=2))
        return

    print("月份      申报/签发  逐件计划   整月风险   合计      回算      用券      余量      余量比例  偏差%  窄转角超计划  券够用")
    for ledger in ledgers:
        print(
            f"{ledger.month_id}  "
            f"{ledger.issued_minutes:>8}  "
            f"{ledger.plan_total_minutes:>8.2f}  "
            f"{ledger.risk_minutes:>8.2f}  "
            f"{ledger.aggregate_minutes:>8.2f}  "
            f"{ledger.recalc_minutes:>8.2f}  "
            f"{ledger.used_minutes:>8.2f}  "
            f"{ledger.surplus_minutes:>8.2f}  "
            f"{ledger.surplus_ratio:>8.2f}  "
            f"{ledger.actual_deviation_percent:>5.2f}  "
            f"{ledger.narrow_over_plan_count:>6} 件   "
            f"{'是' if ledger.vouchers_sufficient else '否'}"
        )
    sufficient = sum(1 for ledger in ledgers if ledger.vouchers_sufficient)
    ratios = {ledger.surplus_ratio for ledger in ledgers}
    print()
    print(f"申报偏差序列: {', '.join(f'{v}%' for v in DEVIATION_PERCENT)}")
    print(f"平均偏差: {mean_absolute_deviation(DEVIATION_PERCENT):.2f}%（门线 3%）")
    print(f"余量比例: {sorted(ratios)}（八个月同比例）")
    print(f"券够用月份: {sufficient}/8（门线至少 6 个月）")
    print(f"窄转角超计划件数区间: "
          f"{min(ledger.narrow_over_plan_count for ledger in ledgers)}–"
          f"{max(ledger.narrow_over_plan_count for ledger in ledgers)} 件/月（门线 1–7）")


if __name__ == "__main__":
    main()
