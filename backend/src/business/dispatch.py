from math import ceil, isfinite


def settings(options):
    unknown = set(options) - {"crew_budget_minutes", "van_capacity_m3"}
    if unknown:
        raise ValueError(f"未知排班参数 {', '.join(sorted(unknown))}")
    crew_budget = options.get("crew_budget_minutes", 210)
    van_capacity = options.get("van_capacity_m3", 3.4)
    if type(crew_budget) is not int or not 1 <= crew_budget <= 10080:
        raise ValueError("crew_budget_minutes 须为 1–10080 的整数")
    if (type(van_capacity) not in (int, float) or not isfinite(van_capacity)
            or not .001 <= van_capacity <= 100):
        raise ValueError("van_capacity_m3 须在 0.001–100 范围内")
    return crew_budget, int(van_capacity * 1000 + 1e-8)


def allocate(estimates, crew_budget, vehicle_capacity):
    remaining = crew_budget
    spare_volume = vehicle_capacity
    ordered = sorted(estimates, key=lambda item: (item["priority"], item["planned_crew_minutes"], item["case_id"]))
    for item in ordered:
        required = item["planned_crew_minutes"]
        volume = ceil(item["volume_m3"] * 1000 - 1e-8)
        if required > remaining:
            item["action"] = "next_crew_shift"
        elif volume > spare_volume:
            item["action"] = "next_vehicle"
        else:
            item.update(action="dispatch_van", van_slot="榆搬厢车-06")
            remaining -= required
            spare_volume -= volume
    return remaining, round(spare_volume / 1000, 3)
