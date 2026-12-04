"""Represent projected stripe spacing independently of acquisition origin."""
from math import fsum


_RING = tuple(f"luma{position:02d}" for position in range(1, 13))


def _fingerprint(readings):
    average = fsum(readings) / len(readings)
    centered = [value - average for value in readings]
    energy = fsum(value ** 2 for value in centered)
    if energy < 1e-8:
        return [0.0] * 5
    return [fsum(centered[i] * centered[(i + lag) % len(centered)] for i in range(len(centered))) / energy
            for lag in range(2, 7)]


def evaluate(rows, params):
    by_venue = sorted({row["venue"] for row in rows})
    if len(by_venue) < 3:
        raise ValueError("At least three venues are required to check portability.")
    holdout = set(by_venue[::3])
    results, comparisons = [], []
    for row in rows:
        readings = [row[field] for field in _RING]
        correlations = _fingerprint(readings)
        peak = max(correlations)
        # Select the shortest equally strong harmonic rather than its repeats.
        period = next((lag for lag, value in enumerate(correlations, 2)
                       if value >= max(params.min_repeat, peak - 0.08)), None)
        phase = row["phase_index"]
        shift = -phase if phase <= 6 else 12 - phase
        contrast = max(readings) - min(readings)
        fitted = period == row["expected_period"] and contrast >= 30
        validation = row["venue"] in holdout
        if validation:
            comparisons.append(fitted)
        reason = "exposure" if contrast < 30 else "spacing" if not fitted else "origin" if abs(shift) >= 2 else "ready"
        results.append({
            "id": row["id"], "venue": row["venue"], "cue": row["cue"],
            "observed_period": period, "planned_period": row["expected_period"],
            "repeat_peak": round(peak, 8), "acf_lag_2_to_6": ",".join(f"{value:.6f}" for value in correlations),
            "shift_sectors": shift, "contrast": round(contrast, 6), "review": reason != "ready", "reason": reason,
        })
    return {
        "metrics": {"holdout_period_accuracy": round(sum(comparisons) / len(comparisons), 8)},
        "diagnostics": {"ring_sectors": len(_RING), "holdout_venues": sorted(holdout),
                        "holdout_rows": len(comparisons), "minimum_repeat": params.min_repeat},
        "records": results,
    }
