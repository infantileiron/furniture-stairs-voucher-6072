from math import ceil

from .dispatch import allocate, settings
from .estimator import features, fit


def calculate(rows, options):
    crew_budget, vehicle_capacity = settings(options)
    history = sorted((row for row in rows if row["cohort"] == "history"), key=lambda row: row["case_id"])
    candidates = [row for row in rows if row["cohort"] == "candidate"]
    if not candidates:
        raise ValueError("需要至少一条待派单家具记录")
    for row in rows:
        if (not 0 < row["kg"] <= 1000 or row["flights"] not in range(1, 50)
                or not 0 < row["volume_m3"] < 100 or not 0 < row["turn_cm"] < 1000
                or not 0 < row["section_cm"] < 1000 or row["priority"] not in (1, 2, 3)
                or row["detachable"] not in ("yes", "no")):
            raise ValueError(f"工单 {row['case_id']} 的重量、楼段、尺寸、可拆标记或优先级无效")
        if row["cohort"] == "history" and not 0 < (row["crew_minutes"] or 0) <= 10080:
            raise ValueError(f"历史工单 {row['case_id']} 需要正数实测人分钟")
    hasher, model, reserve, metrics, support, combinations, limits = fit(history)
    items = []
    pending = []
    for row in sorted(candidates, key=lambda case: case["case_id"]):
        clearance = row["turn_cm"] - row["section_cm"]
        item = {"case_id": row["case_id"], "priority": row["priority"],
                "clearance_cm": clearance, "volume_m3": row["volume_m3"]}
        if clearance < 6:
            item["action"] = "confirm_disassembly" if row["detachable"] == "yes" else "survey_staircase"
        elif (any(row[name] not in known for name, known in support.items())
              or (row["furniture"], row["stair"]) not in combinations):
            item["action"] = "manual_unseen_combination"
        elif any(not lower <= row[name] <= upper for name, (lower, upper) in limits.items()):
            item["action"] = "manual_outside_history"
        else:
            predicted = max(1.0, float(model.predict(hasher.transform([features(row)]))[0]))
            item.update(predicted_crew_minutes=round(predicted, 2), planned_crew_minutes=ceil(predicted + reserve))
            pending.append(item)
        items.append(item)
    crew_left, volume_left = allocate(pending, crew_budget, vehicle_capacity)
    metrics.update(available_crew_minutes=crew_budget, unallocated_crew_minutes=crew_left,
                   unallocated_vehicle_m3=volume_left)
    return {"metrics": metrics, "items": items}
