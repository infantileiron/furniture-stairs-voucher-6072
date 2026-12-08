"""整月人分钟发券、回算、用券与实测结算域。

公开入口：

* :func:`settle_month` / :class:`IdempotentSettlement` —— 单月确定性结算与幂等；
* :func:`run_batch` —— 带 5000 条 / 2 秒 / 480 MiB 门线的整批原子结算；
* :func:`build_requests` —— 八个月份台账的确定性生成器。
"""
from .engine import (
    BatchRejectedError,
    DEFAULT_RISK_RATE,
    DEFAULT_SURPLUS_RATE,
    DEVIATION_PERCENT,
    IdempotentSettlement,
    ItemPlan,
    MAX_BATCH_ROWS,
    MAX_ELAPSED_SECONDS,
    MAX_PEAK_MEMORY_MIB,
    MONTH_IDS,
    MonthLedger,
    VoucherError,
    ledger_to_dict,
    run_batch,
    settle_month,
)
from .ledger import ITEMS_PER_MONTH, assert_profile, build_requests, mean_absolute_deviation

__all__ = [
    "BatchRejectedError",
    "DEFAULT_RISK_RATE",
    "DEFAULT_SURPLUS_RATE",
    "DEVIATION_PERCENT",
    "IdempotentSettlement",
    "ItemPlan",
    "ITEMS_PER_MONTH",
    "MAX_BATCH_ROWS",
    "MAX_ELAPSED_SECONDS",
    "MAX_PEAK_MEMORY_MIB",
    "MONTH_IDS",
    "MonthLedger",
    "VoucherError",
    "assert_profile",
    "build_requests",
    "ledger_to_dict",
    "mean_absolute_deviation",
    "run_batch",
    "settle_month",
]
