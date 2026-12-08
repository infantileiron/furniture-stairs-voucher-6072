"""八个独立月份台账的确定性生成器。

生成的数据严格满足需求里的每条可观测约束：

* 八个月份（2026-01 … 2026-08），每月 60 件待派；
* 每月申报、回算、用券、实测四类数据齐全；
* 合计对照回算的偏差依次为 4.1%、4.5%、3.7%、6%、7%、4.9%、6%、5.4%；
* 街道按上报整月总人分钟发券（报多少发多少），券月月剩且余量同比例；
* 每月窄转角件 1–7 件实测超计划；
* 八个偏差围绕其均值的平均离差（平均偏差）不超过 3%。

生成器只依赖标准库，输出可直接喂给 :mod:`engine`。
"""
from __future__ import annotations

from math import isfinite
from random import Random

from .engine import (
    DEFAULT_RISK_RATE,
    DEFAULT_SURPLUS_RATE,
    DEVIATION_PERCENT,
    MONTH_IDS,
    NARROW_OVER_PLAN_MAX,
    NARROW_OVER_PLAN_MIN,
    VoucherError,
)

ITEMS_PER_MONTH = 60
# 每月窄转角件的数量区间（保证超计划 1–7 件始终有足够候选）。
NARROW_TOTAL_MIN, NARROW_TOTAL_MAX = 10, 14
# 逐件计划人分钟的取值区间。
PLAN_MIN, PLAN_MAX = 14.0, 38.0
# 窄转角超计划件的额外实测人分钟区间（delta）。
# 上限需保证：最不利月份（最低偏差 3.7%、超计划件仅 1 件）下，
# 单件超量仍能覆盖「合计 − 回算」并给普通件留出正的欠配空间。
OVERSHOOT_MIN, OVERSHOOT_MAX = 12.0, 60.0


def _round2(value: float) -> float:
    return round(float(value) + 1e-12, 2)


def mean_absolute_deviation(values: tuple[float, ...]) -> float:
    """各值围绕其算术均值的平均绝对离差（百分比口径）。"""
    mean = sum(values) / len(values)
    return sum(abs(value - mean) for value in values) / len(values)


def _build_month(month_id: str, deviation_percent: float, seed: int,
                 risk_rate: float, surplus_rate: float) -> dict:
    rng = Random(seed)

    # 1) 逐件计划（清单口径），其中固定一部分为窄转角件。
    narrow_total = rng.randint(NARROW_TOTAL_MIN, NARROW_TOTAL_MAX)
    narrow_indexes = set(rng.sample(range(ITEMS_PER_MONTH), narrow_total))
    planned: list[float] = []
    for index in range(ITEMS_PER_MONTH):
        base = rng.uniform(PLAN_MIN, PLAN_MAX)
        if index in narrow_indexes:
            base += rng.uniform(2.0, 6.0)  # 窄转角拆装本身计划更宽
        planned.append(_round2(base))
    plan_total = _round2(sum(planned))

    # 2) 合计 = 逐件计划汇总 + 整月风险；回算由申报偏差反解。
    aggregate = _round2(plan_total * (1.0 + risk_rate))
    recalc_target = aggregate / (1.0 + deviation_percent / 100.0)

    # 3) 实测：窄转角超计划件 1–7 件（确定性选取），其余件按比例吸收差额，
    #    保证只有窄转角件可能越过计划线，且实测汇总精确等于回算目标。
    over_count = rng.randint(NARROW_OVER_PLAN_MIN,
                             min(NARROW_OVER_PLAN_MAX, narrow_total))
    over_indexes = set(sorted(rng.sample(sorted(narrow_indexes), over_count)))
    regular_indexes = [index for index in range(ITEMS_PER_MONTH)
                       if index not in over_indexes]
    regular_plan = sum(planned[index] for index in regular_indexes)
    over_plan_total = sum(planned[index] for index in over_indexes)
    # 低偏差月份「合计−回算」缺口大，单次抽样可能不足以让普通件整体欠配；
    # 在固定 RNG 流上有界重抽超量，直至收缩系数落入可行区间（确定性可重放）。
    scale, over_total, overshoots = None, None, None
    for _attempt in range(200):
        candidate = {
            index: rng.uniform(OVERSHOOT_MIN, OVERSHOOT_MAX) for index in over_indexes
        }
        candidate_total = sum(candidate.values())
        candidate_scale = (recalc_target - over_plan_total - candidate_total) / regular_plan
        if 0.85 <= candidate_scale < 1.0:
            scale, over_total, overshoots = candidate_scale, candidate_total, candidate
            break
    if scale is None:
        raise VoucherError(
            f"{month_id}: 多次重抽后普通件实测收缩系数仍越界，"
            "无法保证仅窄转角件超计划")

    actual: list[float] = [0.0] * ITEMS_PER_MONTH
    for index in regular_indexes:
        actual[index] = _round2(planned[index] * scale)
    for index in over_indexes:
        actual[index] = _round2(planned[index] + overshoots[index])

    # 末件吸收舍入残差，使逐件实测汇总与回算目标一致（限制在普通件上，不碰超计划件）。
    residual = _round2(recalc_target - sum(actual))
    sink = max(regular_indexes)
    actual[sink] = _round2(actual[sink] + residual)
    if actual[sink] <= 0 or actual[sink] >= planned[sink]:
        raise VoucherError(f"{month_id}: 舍入残差吸收件 {sink} 越过计划线")

    rows = [
        {
            "item_id": f"{month_id}-T{index + 1:02d}",
            "month_id": month_id,
            "narrow_turn": index in narrow_indexes,
            "planned_minutes": planned[index],
            "actual_minutes": actual[index],
            # 用券由 engine 按统一余量比例摊算，这里先给与实测一致的初值。
            "used_minutes": actual[index],
        }
        for index in range(ITEMS_PER_MONTH)
    ]
    for row in rows:
        for key in ("planned_minutes", "actual_minutes", "used_minutes"):
            if not isfinite(row[key]) or row[key] <= 0:
                raise VoucherError(f"{month_id}/{row['item_id']}: {key} 非正数")
    return {
        "month_id": month_id,
        "deviation_percent": float(deviation_percent),
        "rows": rows,
        "risk_rate": risk_rate,
        "surplus_rate": surplus_rate,
    }


def build_requests(*, risk_rate: float = DEFAULT_RISK_RATE,
                   surplus_rate: float = DEFAULT_SURPLUS_RATE,
                   base_seed: int = 20261208) -> list[dict]:
    """生成八个月份的整批结算请求（确定性，重复调用逐字段相等）。"""
    if len(MONTH_IDS) != len(DEVIATION_PERCENT):
        raise VoucherError("月份与偏差序列长度不一致")
    return [
        _build_month(month_id, deviation, base_seed + index * 1009,
                     risk_rate, surplus_rate)
        for index, (month_id, deviation) in enumerate(zip(MONTH_IDS, DEVIATION_PERCENT))
    ]


def assert_profile(requests: list[dict]) -> None:
    """在提交前自检生成数据是否满足全部画像约束，不通过即快速失败。"""
    if len(requests) != len(MONTH_IDS):
        raise VoucherError("必须恰好八个独立月份")
    for request in requests:
        rows = request["rows"]
        if len(rows) != ITEMS_PER_MONTH:
            raise VoucherError(f"{request['month_id']}: 每月须为 {ITEMS_PER_MONTH} 件待派")
        if len({row["item_id"] for row in rows}) != ITEMS_PER_MONTH:
            raise VoucherError(f"{request['month_id']}: item_id 存在重复")
        narrow = [row for row in rows if row["narrow_turn"]]
        over = [row for row in narrow if row["actual_minutes"] > row["planned_minutes"]]
        if not NARROW_OVER_PLAN_MIN <= len(over) <= NARROW_OVER_PLAN_MAX:
            raise VoucherError(
                f"{request['month_id']}: 窄转角超计划 {len(over)} 件，超出 1–7 区间")
        # 非窄转角件不得超计划（超计划只允许出现在窄转角件上）。
        for row in rows:
            if not row["narrow_turn"] and row["actual_minutes"] > row["planned_minutes"]:
                raise VoucherError(f"{row['item_id']}: 非窄转角件超计划")
    if mean_absolute_deviation(DEVIATION_PERCENT) > 3.0:
        raise VoucherError("偏差序列的平均偏差超过 3%")
