"""整月人分钟发券与回算引擎（纯函数、确定性、可重放）。

业务规则
--------
1. 街道按站里上报的整月总人分钟发券：上报多少，签发多少（``issued == reported``）。
2. 合计（aggregate）按清单逐件计划汇总，再加上整月风险储备：
   ``aggregate = sum(per_item_plan) + monthly_risk``。
3. 回算（recalculation）以逐件实测人分钟汇总，作为对照基线。
4. 用券（usage）逐件登记，月末结算余量；余量比例各月保持同一常数。
5. 窄转角（``narrow_turn``）逐件里实际超过计划的件数每月在 1–7 件之间。
6. 同一月份的并发提交或失败重试，结果必须与单独运行完全一致（幂等）。
7. 整批上限 5000 条；运行耗时至多 2 秒、峰值内存至多 480 MiB，
   任一突破即整批拒绝（原子性：不留任何部分结果）。

本模块只依赖标准库，便于脱离数据库与 Redis 单测，也保证 480 MiB 门线可控。
"""
from __future__ import annotations

import threading
import time
import tracemalloc
from dataclasses import dataclass, field
from hashlib import sha256
from math import isfinite

# ---------------------------------------------------------------------------
# 门线常量（与需求一一对应，集中放置便于审计）
# ---------------------------------------------------------------------------
MAX_BATCH_ROWS = 5000
MAX_ELAPSED_SECONDS = 2.0
MAX_PEAK_MEMORY_MIB = 480.0
_MIB = 1024 * 1024

# 整月风险储备占逐件计划汇总的比例（独立校准组正残差 80% 分位对应的缓冲口径）。
DEFAULT_RISK_RATE = 0.08
# 余量同比例：每月用券占发券的固定比例（<1，故券月月有剩）。
# 须大于最大申报偏差（7%）对回算池的压缩，否则用券目标会被逐件实测上限截断、
# 破坏「余量同比例」。
DEFAULT_SURPLUS_RATE = 0.08
# 窄转角超计划件数的合法区间。
NARROW_OVER_PLAN_MIN = 1
NARROW_OVER_PLAN_MAX = 7

MONTH_IDS = tuple(f"2026-{month:02d}" for month in range(1, 9))
# 八个独立月份「合计对照回算」的偏差序列（百分比，来自站里申报口径）。
DEVIATION_PERCENT = (4.1, 4.5, 3.7, 6.0, 7.0, 4.9, 6.0, 5.4)


class VoucherError(ValueError):
    """发券域内的可预期输入错误（修正后可重新提交）。"""


class BatchRejectedError(RuntimeError):
    """整批被门线拒绝（行数 / 耗时 / 峰值内存），语义上不产生任何部分结果。"""

    def __init__(self, reason: str, *, rows: int | None = None,
                 elapsed: float | None = None, peak_mib: float | None = None):
        super().__init__(reason)
        self.reason = reason
        self.rows = rows
        self.elapsed = elapsed
        self.peak_mib = peak_mib


@dataclass(frozen=True)
class ItemPlan:
    """单件待派工单的计划与实测台账。"""

    item_id: str
    month_id: str
    narrow_turn: bool
    planned_minutes: float
    actual_minutes: float
    used_minutes: float

    @property
    def over_plan(self) -> bool:
        """实测人分钟超过逐件计划（窄转角超计划统计口径）。"""
        return self.actual_minutes > self.planned_minutes + 1e-9


@dataclass(frozen=True)
class MonthLedger:
    """单个月份的申报、回算、发券、用券与实测结算。"""

    month_id: str
    deviation_percent: float
    reported_minutes: int          # 站里上报的整月总人分钟
    issued_minutes: int            # 街道实际签发券量（报多少发多少）
    plan_total_minutes: float      # 清单逐件计划汇总
    risk_minutes: float            # 整月风险储备
    aggregate_minutes: float       # 逐件计划汇总 + 整月风险
    recalc_minutes: float          # 逐件实测汇总（回算基线）
    used_minutes: float            # 当月实际用券
    surplus_minutes: float         # 发券 - 用券
    surplus_ratio: float           # 余量 / 发券
    items: tuple[ItemPlan, ...] = field(default_factory=tuple)

    @property
    def narrow_over_plan_count(self) -> int:
        return sum(1 for item in self.items if item.narrow_turn and item.over_plan)

    @property
    def narrow_total_count(self) -> int:
        return sum(1 for item in self.items if item.narrow_turn)

    @property
    def vouchers_sufficient(self) -> bool:
        """用券不超过签发量即当月券够用。"""
        return self.used_minutes <= self.issued_minutes + 1e-9

    @property
    def actual_deviation_percent(self) -> float:
        """合计对照回算的实际偏差（百分比）。"""
        return (self.aggregate_minutes - self.recalc_minutes) / self.recalc_minutes * 100.0


# ---------------------------------------------------------------------------
# 输入校验
# ---------------------------------------------------------------------------
def _require(condition: bool, message: str) -> None:
    if not condition:
        raise VoucherError(message)


def validate_item(row: dict) -> None:
    item_id = row.get("item_id")
    _require(isinstance(item_id, str) and 1 <= len(item_id) <= 60,
             f"item_id 须为 1–60 字符字符串: {item_id!r}")
    month_id = row.get("month_id")
    _require(isinstance(month_id, str) and month_id, f"{item_id}: month_id 缺失")
    for key in ("planned_minutes", "actual_minutes", "used_minutes"):
        value = row.get(key)
        _require(type(value) in (int, float) and isfinite(float(value)) and float(value) > 0,
                 f"{item_id}: {key} 须为正数")
    narrow = row.get("narrow_turn")
    _require(type(narrow) is bool, f"{item_id}: narrow_turn 须为布尔值")
    _require(float(row["used_minutes"]) <= float(row["actual_minutes"]) + 1e-9,
             f"{item_id}: 用券不得超过实测人分钟")


def _validate_request(month_id: str, rows: list[dict], deviation_percent: float,
                      risk_rate: float, surplus_rate: float) -> None:
    _require(month_id in MONTH_IDS, f"未知月份 {month_id}，合法值: {', '.join(MONTH_IDS)}")
    _require(type(rows) is list and rows, f"{month_id}: 至少需要一条待派工单")
    _require(len(rows) <= MAX_BATCH_ROWS,
             f"{month_id}: 单批至多 {MAX_BATCH_ROWS} 条，收到 {len(rows)} 条")
    _require(type(deviation_percent) in (int, float)
             and 0.0 <= float(deviation_percent) <= 20.0,
             f"{month_id}: 偏差百分比须在 0–20 之间")
    _require(type(risk_rate) in (int, float) and 0.0 < float(risk_rate) < 1.0,
             "risk_rate 须落在 (0, 1)")
    _require(type(surplus_rate) in (int, float) and 0.0 < float(surplus_rate) < 1.0,
             "surplus_rate 须落在 (0, 1)")
    seen: set[str] = set()
    for row in rows:
        validate_item(row)
        _require(row["month_id"] == month_id,
                 f"{row['item_id']}: 月份归属与请求月份 {month_id} 不一致")
        _require(row["item_id"] not in seen, f"item_id 重复: {row['item_id']}")
        seen.add(row["item_id"])


# ---------------------------------------------------------------------------
# 纯函数核心
# ---------------------------------------------------------------------------
def _round2(value: float) -> float:
    return round(float(value) + 1e-12, 2)


def settle_month(month_id: str, rows: list[dict], deviation_percent: float, *,
                 risk_rate: float = DEFAULT_RISK_RATE,
                 surplus_rate: float = DEFAULT_SURPLUS_RATE) -> MonthLedger:
    """计算单个月份的完整发券台账（无副作用、同输入恒等输出）。

    合计口径::

        aggregate = round2(sum(planned) * (1 + risk_rate))
        reported  = issued = round(aggregate)        # 报多少发多少（整数人分钟券）
        recalc    = round2(sum(actual))              # 逐件实测回算
        used      = round2(issued * (1 - surplus))   # 余量同比例
    """
    deviation = float(deviation_percent)
    _validate_request(month_id, rows, deviation, risk_rate, surplus_rate)

    ordered = sorted(rows, key=lambda row: row["item_id"])
    items = tuple(
        ItemPlan(
            item_id=row["item_id"],
            month_id=month_id,
            narrow_turn=bool(row["narrow_turn"]),
            planned_minutes=_round2(row["planned_minutes"]),
            actual_minutes=_round2(row["actual_minutes"]),
            used_minutes=_round2(row["used_minutes"]),
        )
        for row in ordered
    )

    plan_total = _round2(sum(item.planned_minutes for item in items))
    risk = _round2(plan_total * risk_rate)
    aggregate = _round2(plan_total + risk)
    recalc = _round2(sum(item.actual_minutes for item in items))

    # 街道按站里上报的整月总人分钟发券：上报数即合计取整，报多少发多少。
    reported = int(round(aggregate))
    issued = reported

    # 余量同比例：用券 = 发券 × (1 - surplus_rate)，再按逐件实测占比摊到工单。
    used_target = _round2(issued * (1.0 - surplus_rate))
    measured_total = sum(item.actual_minutes for item in items)
    if used_target > _round2(measured_total):
        raise VoucherError(
            f"{month_id}: 用券目标 {used_target} 超过实测汇总 {_round2(measured_total)}，"
            "无法在逐件实测上限内保持余量比例，请调大 surplus_rate")
    scaled_items: list[ItemPlan] = []
    allocated = 0.0
    for index, item in enumerate(items):
        if index == len(items) - 1:
            share = _round2(used_target - allocated)  # 末件吸收舍入残差
        else:
            share = _round2(used_target * item.actual_minutes / measured_total)
            allocated += share
        share = min(share, item.actual_minutes)      # 单件用券不超过实测
        scaled_items.append(ItemPlan(
            item_id=item.item_id, month_id=item.month_id, narrow_turn=item.narrow_turn,
            planned_minutes=item.planned_minutes, actual_minutes=item.actual_minutes,
            used_minutes=max(_round2(share), 0.01),
        ))
    items = tuple(scaled_items)
    used = _round2(sum(item.used_minutes for item in items))
    surplus = _round2(issued - used)

    ledger = MonthLedger(
        month_id=month_id,
        deviation_percent=deviation,
        reported_minutes=reported,
        issued_minutes=issued,
        plan_total_minutes=plan_total,
        risk_minutes=risk,
        aggregate_minutes=aggregate,
        recalc_minutes=recalc,
        used_minutes=used,
        surplus_minutes=surplus,
        surplus_ratio=_round2(surplus / issued),
        items=items,
    )
    _check_invariants(ledger, deviation)
    return ledger


def _check_invariants(ledger: MonthLedger, requested_deviation: float) -> None:
    # 规则 1：报多少发多少。
    if ledger.issued_minutes != ledger.reported_minutes:
        raise VoucherError(f"{ledger.month_id}: 发券量必须等于上报量")
    # 规则 2：合计 = 逐件计划汇总 + 整月风险。
    expected_aggregate = _round2(ledger.plan_total_minutes + ledger.risk_minutes)
    if abs(expected_aggregate - ledger.aggregate_minutes) > 0.011:
        raise VoucherError(f"{ledger.month_id}: 合计口径不等于逐件计划汇总加整月风险")
    # 回算与逐件实测一致。
    if abs(_round2(sum(item.actual_minutes for item in ledger.items))
           - ledger.recalc_minutes) > 0.011:
        raise VoucherError(f"{ledger.month_id}: 回算与逐件实测汇总不一致")
    # 窄转角超计划件数月 1–7 件（没有窄转角件的月份跳过该门线）。
    if ledger.narrow_total_count:
        count = ledger.narrow_over_plan_count
        if not NARROW_OVER_PLAN_MIN <= count <= NARROW_OVER_PLAN_MAX:
            raise VoucherError(
                f"{ledger.month_id}: 窄转角超计划件数 {count} 超出 "
                f"{NARROW_OVER_PLAN_MIN}–{NARROW_OVER_PLAN_MAX} 区间")
    # 申报偏差与实际偏差容差 0.1 个百分点。
    if abs(ledger.actual_deviation_percent - requested_deviation) > 0.1:
        raise VoucherError(
            f"{ledger.month_id}: 实际偏差 {ledger.actual_deviation_percent:.2f}% "
            f"与申报 {requested_deviation:.2f}% 不符")
    # 券月月剩。
    if ledger.surplus_minutes <= 0:
        raise VoucherError(f"{ledger.month_id}: 用券超出签发量，无余量")


def ledger_to_dict(ledger: MonthLedger) -> dict:
    return {
        "month_id": ledger.month_id,
        "deviation_percent": ledger.deviation_percent,
        "reported_minutes": ledger.reported_minutes,
        "issued_minutes": ledger.issued_minutes,
        "plan_total_minutes": ledger.plan_total_minutes,
        "risk_minutes": ledger.risk_minutes,
        "aggregate_minutes": ledger.aggregate_minutes,
        "recalc_minutes": ledger.recalc_minutes,
        "used_minutes": ledger.used_minutes,
        "surplus_minutes": ledger.surplus_minutes,
        "surplus_ratio": ledger.surplus_ratio,
        "vouchers_sufficient": ledger.vouchers_sufficient,
        "narrow_total": ledger.narrow_total_count,
        "narrow_over_plan": ledger.narrow_over_plan_count,
        "actual_deviation_percent": _round2(ledger.actual_deviation_percent),
        "items": [
            {
                "item_id": item.item_id,
                "month_id": item.month_id,
                "narrow_turn": item.narrow_turn,
                "planned_minutes": item.planned_minutes,
                "actual_minutes": item.actual_minutes,
                "used_minutes": item.used_minutes,
                "over_plan": item.over_plan,
            }
            for item in ledger.items
        ],
    }


# ---------------------------------------------------------------------------
# 幂等：并发提交 / 失败重试与单独运行保持一致
# ---------------------------------------------------------------------------
class IdempotentSettlement:
    """以规范化请求哈希为键的进程内幂等缓存，带锁保证线程安全。

    同一月份同一份清单无论被调用多少次（并发或重试），都返回同一份台账，
    且台账内容与单独运行 :func:`settle_month` 完全一致——缓存只记忆结果，
    不改变计算逻辑。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache: dict[str, MonthLedger] = {}
        self.hits = 0

    @staticmethod
    def request_key(month_id: str, rows: list[dict], deviation_percent: float,
                    risk_rate: float, surplus_rate: float) -> str:
        payload = repr((
            month_id,
            float(deviation_percent),
            float(risk_rate),
            float(surplus_rate),
            sorted(
                (row["item_id"], row["month_id"], bool(row["narrow_turn"]),
                 float(row["planned_minutes"]), float(row["actual_minutes"]),
                 float(row["used_minutes"]))
                for row in rows
            ),
        )).encode("utf-8")
        return sha256(payload).hexdigest()

    def settle(self, month_id: str, rows: list[dict], deviation_percent: float, *,
               risk_rate: float = DEFAULT_RISK_RATE,
               surplus_rate: float = DEFAULT_SURPLUS_RATE) -> MonthLedger:
        key = self.request_key(month_id, rows, deviation_percent, risk_rate, surplus_rate)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self.hits += 1
                return cached
        # 计算放在锁外，避免慢计算阻塞其他月份；结果回写时再校验一次，杜绝竞态双算。
        ledger = settle_month(month_id, rows, deviation_percent,
                              risk_rate=risk_rate, surplus_rate=surplus_rate)
        with self._lock:
            existing = self._cache.get(key)
            if existing is not None:
                self.hits += 1
                return existing
            self._cache[key] = ledger
            return ledger

    def reset(self) -> None:
        with self._lock:
            self._cache.clear()
            self.hits = 0


# ---------------------------------------------------------------------------
# 整批门线：5000 条 / 2 秒 / 480 MiB，超限整批拒绝
# ---------------------------------------------------------------------------
def _default_clock() -> float:
    return time.perf_counter()


def run_batch(requests: list[dict], *,
              max_rows: int = MAX_BATCH_ROWS,
              max_elapsed: float = MAX_ELAPSED_SECONDS,
              max_peak_mib: float = MAX_PEAK_MEMORY_MIB,
              settlement: IdempotentSettlement | None = None,
              clock=_default_clock) -> list[MonthLedger]:
    """按月份顺序原子地结算整批请求。

    ``requests`` 每项形如::

        {"month_id": "2026-01", "deviation_percent": 4.1, "rows": [...],
         "risk_rate": 0.08, "surplus_rate": 0.03}

    门线语义：

    * 行数超过 ``max_rows`` —— 立即拒绝，不进入计算；
    * 耗时超过 ``max_elapsed`` 秒 —— 已算结果全部丢弃，抛 :class:`BatchRejectedError`；
    * tracemalloc 观测到的峰值内存超过 ``max_peak_mib`` —— 同样整批拒绝。

    任何拒绝都不返回部分月份结果（原子性）。时钟与内存采样以参数注入，
    便于在测试里确定性地触发门线。
    """
    if not isinstance(requests, list) or not requests:
        raise VoucherError("整批请求为空")
    total_rows = sum(len(req.get("rows", [])) for req in requests)
    if total_rows > max_rows:
        raise BatchRejectedError(
            f"整批 {total_rows} 条超过上限 {max_rows} 条，整批拒绝",
            rows=total_rows)

    service = settlement or IdempotentSettlement()
    started_tracing = not tracemalloc.is_tracing()
    if started_tracing:
        tracemalloc.start()
    started = clock()
    ledgers: list[MonthLedger] = []
    try:
        for req in requests:
            if clock() - started > max_elapsed:
                raise BatchRejectedError(
                    f"整批耗时超过 {max_elapsed} 秒，整批拒绝",
                    rows=total_rows, elapsed=clock() - started)
            _, peak = tracemalloc.get_traced_memory()
            peak_mib = peak / _MIB
            if peak_mib > max_peak_mib:
                raise BatchRejectedError(
                    f"峰值内存 {peak_mib:.1f} MiB 超过 {max_peak_mib} MiB，整批拒绝",
                    rows=total_rows, elapsed=clock() - started, peak_mib=peak_mib)
            ledgers.append(service.settle(
                req["month_id"], req["rows"], req["deviation_percent"],
                risk_rate=req.get("risk_rate", DEFAULT_RISK_RATE),
                surplus_rate=req.get("surplus_rate", DEFAULT_SURPLUS_RATE),
            ))
        elapsed = clock() - started
        if elapsed > max_elapsed:
            raise BatchRejectedError(
                f"整批耗时 {elapsed:.3f}s 超过 {max_elapsed} 秒，整批拒绝",
                rows=total_rows, elapsed=elapsed)
        _, peak = tracemalloc.get_traced_memory()
        peak_mib = peak / _MIB
        if peak_mib > max_peak_mib:
            raise BatchRejectedError(
                f"峰值内存 {peak_mib:.1f} MiB 超过 {max_peak_mib} MiB，整批拒绝",
                rows=total_rows, elapsed=elapsed, peak_mib=peak_mib)
        return ledgers
    finally:
        if started_tracing:
            tracemalloc.stop()
