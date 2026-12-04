"""Choose a stripe-spacing threshold that can travel to a new theatre.

Tuning and blind validation stay separated by venue: a venue that has ever
been used to choose candidates can never serve as a blind venue, in this
batch or any later one.  Sealing fixes the candidate values, the current
value and the blind venue list before any holdout label or score is
visible.  A new value is signed only when the candidate is the sole leader
on venue-equal accuracy and also clears the original handoff gate.
"""
from math import fsum

from src.domain import algorithm
from src.domain.contract import RULE


MIN_BLIND_VENUES = 2
DEFAULT_ACTIVE = 0.62
LOWEST_THRESHOLD = 0.45
HIGHEST_THRESHOLD = 0.8
CANDIDATE_GRID = tuple(round(LOWEST_THRESHOLD + 0.05 * step, 3) for step in range(8))
GATE = RULE["threshold"]


def normalize_values(values):
    """Round and validate a set of candidate or current repeat strengths."""
    cleaned = sorted({round(float(value), 3) for value in values})
    for value in cleaned:
        if value < LOWEST_THRESHOLD or value > HIGHEST_THRESHOLD:
            raise ValueError(f"Repeat strengths must fall between {LOWEST_THRESHOLD} and {HIGHEST_THRESHOLD}.")
    return cleaned


def _macro(entry):
    per_venue = entry["venues"]
    return fsum(score["accuracy"] for score in per_venue.values()) / len(per_venue)


def _exact(entry):
    return fsum(score["correct"] / score["rows"] for score in entry["venues"].values()) / len(entry["venues"])


def evaluate_snapshot(snapshot, thresholds):
    """Score each threshold on the sealed blind rows, weighting venues equally."""
    venues = sorted(snapshot)
    if not venues:
        raise ValueError("No blind venue observations were sealed.")
    entries = {}
    for threshold in thresholds:
        per_venue = {}
        for venue in venues:
            rows = snapshot[venue]
            correct = 0
            for row in rows:
                measured = algorithm.classify(row["readings"], threshold)
                correct += int(measured["period"] == row["expected_period"]
                               and measured["contrast"] >= algorithm.CONTRAST_MIN)
            per_venue[venue] = {"rows": len(rows), "correct": correct,
                                "accuracy": correct / len(rows)}
        entries[threshold] = {
            "threshold": threshold,
            "macro_accuracy": round(_macro({"venues": per_venue}), 8),
            "venues": per_venue,
        }
    return {"venue_equal": True, "venues": venues, "thresholds": entries}


def ranking(entries, candidates, active):
    """Rank candidates and the current value; report whether the top is alone."""
    scores = entries["thresholds"]
    values = sorted(set(candidates) | {active})
    missing = sorted(set(values) - set(scores))
    if missing:
        raise ValueError(f"Score the current value before comparing: {missing}.")
    ordered = sorted(values, key=lambda value: (-_exact(scores[value]), value))
    best = _exact(scores[ordered[0]])
    tied = [value for value in ordered if _exact(scores[value]) == best]
    return ordered, tied, best


def compare(entries, candidates, active, gate=GATE):
    """Decide whether any candidate may be signed as the new value."""
    ordered, tied, best = ranking(entries, candidates, active)
    leader = ordered[0]
    sole = len(tied) == 1
    scores = entries["thresholds"]
    outcome = {
        "ranking": [{"threshold": value, "macro_accuracy": round(_exact(scores[value]), 8)}
                    for value in ordered],
        "leader": leader,
        "sole_leader": sole,
        "tied_thresholds": tied,
        "gate": gate,
        "leader_accuracy": round(best, 8),
    }
    if not sole:
        return {**outcome, "eligible": False, "code": "not_sole_leader"}
    if leader == active:
        return {**outcome, "eligible": False, "code": "not_a_new_value"}
    if leader not in candidates:
        return {**outcome, "eligible": False, "code": "not_a_candidate"}
    if best < gate:
        return {**outcome, "eligible": False, "code": "gate_not_met"}
    return {**outcome, "eligible": True, "code": "ok", "signed_threshold": leader}


def labels(snapshot):
    """Publish the held-out labels only after unblinding."""
    return {
        venue: [{"dataset_id": row["dataset_id"], "id": row["id"], "cue": row["cue"],
                 "expected_period": row["expected_period"]}
                for row in rows]
        for venue, rows in sorted(snapshot.items())
    }


def public_scores(entries):
    return {"venue_equal": True, "venues": entries["venues"],
            "thresholds": [entries["thresholds"][value] for value in sorted(entries["thresholds"])]}

