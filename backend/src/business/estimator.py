import numpy as np
from sklearn.feature_extraction import FeatureHasher
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupShuffleSplit

CATEGORIES = ("furniture", "stair", "detachable")


def features(row):
    return {
        "weight/10": row["kg"] / 10,
        "flights": row["flights"],
        "volume": row["volume_m3"],
        "turn_clearance/10": (row["turn_cm"] - row["section_cm"]) / 10,
        **{f"{name}={row[name]}": 1 for name in CATEGORIES},
        f"furniture={row['furniture']}|stair={row['stair']}": 1,
        f"furniture={row['furniture']}|detachable={row['detachable']}": 1,
    }


def fit(history):
    groups = np.asarray([row["batch"] for row in history])
    minutes = np.asarray([row["crew_minutes"] for row in history], dtype=float)
    if len(history) < 36 or len(set(groups)) < 7 or not np.all(np.isfinite(minutes)):
        raise ValueError("需至少 7 个历史班日、36 条有实测人分钟的记录")
    hasher = FeatureHasher(n_features=128, input_type="dict", alternate_sign=True)
    x = hasher.transform([features(row) for row in history])
    development, test = next(GroupShuffleSplit(n_splits=1, test_size=.24, random_state=46).split(x, groups=groups))
    inner_fit, inner_cal = next(GroupShuffleSplit(n_splits=1, test_size=.30, random_state=4640)
                                .split(x[development], groups=groups[development]))
    train, calibration = development[inner_fit], development[inner_cal]
    model = Ridge(alpha=1.4, solver="lsqr").fit(x[train], minutes[train])
    residuals = np.maximum(0, minutes[calibration] - model.predict(x[calibration]))
    reserve = float(np.quantile(residuals, .80, method="higher"))
    held_out = model.predict(x[test])
    metrics = {
        "held_out_jobs": len(test),
        "held_out_days": sorted(set(groups[test])),
        "calibration_days": sorted(set(groups[calibration])),
        "training_days": sorted(set(groups[train])),
        "test_mae_crew_minutes": round(float(np.mean(np.abs(minutes[test] - held_out))), 4),
        "baseline_mae_crew_minutes": round(float(np.mean(np.abs(minutes[test] - np.median(minutes[train])))), 4),
        "calibration_reserve_crew_minutes": round(reserve, 4),
        "reserved_test_coverage": round(float(np.mean(minutes[test] <= held_out + reserve)), 4),
    }
    support = {
        name: {history[i][name] for i in train}
        for name in CATEGORIES
    }
    combinations = {(history[i]["furniture"], history[i]["stair"]) for i in train}
    limits = {
        name: (min(history[i][name] for i in train), max(history[i][name] for i in train))
        for name in ("kg", "flights", "volume_m3")
    }
    return hasher, model, reserve, metrics, support, combinations, limits
