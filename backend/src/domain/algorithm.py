"""Represent projected stripe spacing independently of acquisition origin."""
from math import fsum


_RING = tuple(f"luma{position:02d}" for position in range(1, 13))
CONTRAST_MIN = 30.0
HARMONIC_MARGIN = 0.08


def profile(readings):
    """Return the circular autocorrelation profile and exposure contrast.

    The profile is independent of where the acquisition ring started, so a
    rotated rehearsal still produces the same spacing fingerprint.
    """
    average = fsum(readings) / len(readings)
    centered = [value - average for value in readings]
    energy = fsum(value ** 2 for value in centered)
    if energy < 1e-8:
        correlations = [0.0] * 5
    else:
        correlations = [fsum(centered[i] * centered[(i + lag) % len(centered)]
                             for i in range(len(centered))) / energy
                        for lag in range(2, 7)]
    return {
        "correlations": correlations,
        "peak": max(correlations),
        "contrast": max(readings) - min(readings),
    }


def _fingerprint(readings):
    return profile(readings)["correlations"]


def period_from(profile_value, minimum_repeat):
    """Select the shortest equally strong harmonic rather than its repeats."""
    peak = profile_value["peak"]
    return next((lag for lag, value in enumerate(profile_value["correlations"], 2)
                 if value >= max(minimum_repeat, peak - HARMONIC_MARGIN)), None)


def classify(readings, minimum_repeat):
    """Classify one ring readout at a given minimum repeat strength."""
    measured = profile(readings)
    period = period_from(measured, minimum_repeat)
    return {
        "period": period,
        "peak": measured["peak"],
        "contrast": measured["contrast"],
        "correlations": measured["correlations"],
    }


def evaluate(rows, params):
    by_venue = sorted({row["venue"] for row in rows})
    if len(by_venue) < 3:
        raise ValueError("At least three venues are required to check portability.")
    holdout = set(by_venue[::3])
    results = []
    venue_comparisons = {venue: [] for venue in holdout}
    for row in rows:
        readings = [row[field] for field in _RING]
        measured = profile(readings)
        peak = measured["peak"]
        period = period_from(measured, params.min_repeat)
        phase = row["phase_index"]
        shift = -phase if phase <= 6 else 12 - phase
        contrast = measured["contrast"]
        fitted = period == row["expected_period"] and contrast >= CONTRAST_MIN
        if row["venue"] in holdout:
            venue_comparisons[row["venue"]].append(fitted)
        reason = "exposure" if contrast < CONTRAST_MIN else "spacing" if not fitted else "origin" if abs(shift) >= 2 else "ready"
        results.append({
            "id": row["id"], "venue": row["venue"], "cue": row["cue"],
            "observed_period": period, "planned_period": row["expected_period"],
            "repeat_peak": round(peak, 8), "acf_lag_2_to_6": ",".join(f"{value:.6f}" for value in measured["correlations"]),
            "shift_sectors": shift, "contrast": round(contrast, 6), "review": reason != "ready", "reason": reason,
        })
    seen = [value for values in venue_comparisons.values() for value in values]
    venue_accuracy = {venue: fsum(values) / len(values) for venue, values in venue_comparisons.items()}
    macro_accuracy = round(fsum(venue_accuracy.values()) / len(venue_accuracy), 8)
    venue_accuracy = {venue: round(value, 8) for venue, value in venue_accuracy.items()}
    return {
        "metrics": {"holdout_period_accuracy": macro_accuracy},
        "diagnostics": {"ring_sectors": len(_RING), "holdout_venues": sorted(holdout),
                        "holdout_rows": len(seen), "holdout_venue_accuracy": venue_accuracy,
                        "minimum_repeat": params.min_repeat},
        "records": results,
    }
