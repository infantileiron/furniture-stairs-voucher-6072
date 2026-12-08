from random import Random


def rows():
    rng = Random(4640)
    records = []
    for index in range(168):
        batch = index // 12
        furniture = rng.choice(("cabinet", "sofa", "desk"))
        stair = rng.choice(("straight", "dogleg", "winder"))
        detachable = rng.choice(("yes", "no"))
        kg = rng.randint(28, 92)
        flights = rng.randint(1, 6)
        section = rng.randint(60, 95)
        clearance = rng.randint(6, 70)
        volume = round(rng.uniform(0.45, 2.5), 3)
        minutes = (12 + 0.45 * kg + 5.5 * flights + 2.5 * volume - 0.12 * clearance
                   + (19 if furniture == "sofa" and stair == "winder" else 0)
                   + (14 if furniture == "cabinet" and detachable == "yes" else 0)
                   + (-1 if batch % 2 else 1) * 2 + rng.gauss(0, 2.25))
        records.append({"case_id": f"YM-H{index:03d}", "cohort": "history", "batch": f"day-{batch:02d}",
                        "furniture": furniture, "stair": stair, "detachable": detachable, "kg": kg,
                        "flights": flights, "turn_cm": section + clearance, "section_cm": section,
                        "volume_m3": volume, "priority": 1, "crew_minutes": round(minutes, 3)})
    quotes = [
        ("cabinet", "dogleg", "yes", 70, 4, 110, 85, 1.5, 1),
        ("sofa", "winder", "no", 81, 4, 111, 88, 1.4, 2),
        ("sofa", "straight", "no", 59, 2, 83, 83, 1.1, 1),
        ("piano", "dogleg", "no", 85, 3, 105, 87, 1.5, 1),
        ("desk", "straight", "yes", 34, 1, 108, 72, 0.6, 3),
        ("cabinet", "dogleg", "yes", 74, 4, 113, 89, 3.3, 2),
    ]
    keys = ("furniture", "stair", "detachable", "kg", "flights", "turn_cm", "section_cm", "volume_m3", "priority")
    for index, values in enumerate(quotes, start=1):
        records.append({"case_id": f"YM-{index:02d}", "cohort": "candidate", "batch": "today",
                        **dict(zip(keys, values)), "crew_minutes": None})
    return records
