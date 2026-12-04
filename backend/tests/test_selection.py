import pytest

from src.domain import algorithm, selection


def solid(period, phase=0, contrast=52.0, base=130.0):
    from math import cos, pi
    return [base + contrast * cos(2 * pi * (position - phase) / period) for position in range(12)]


# Hand-picked noisy reads: the weak ones are still recovered at 0.62 but drop out at 0.80.
SOLID = [solid(period) for period in (2, 3, 4, 6)]
WEAK = [
    [169.661, 111.575, 100.881, 163.596, 89.124, 127.052, 195.176, 123.683, 128.3, 158.095, 128.273, 81.044],
]


def read(readings, period):
    return {"dataset_id": "batch", "id": f"row-{abs(hash(tuple(readings)))%10000}", "cue": "cue-1",
            "expected_period": period, "readings": list(readings)}


def read_period(readings):
    measured = algorithm.profile(readings)
    return algorithm.period_from(measured, 0.62)


def snapshot(venues, periods):
    return {venue: [read(SOLID[period - 2], period) for period in periods] for venue in venues}


def test_rotation_keeps_period_and_peak():
    readings = solid(3, phase=4)
    baseline = algorithm.profile(readings)
    for shift in range(12):
        moved = algorithm.profile(readings[shift:] + readings[:shift])
        assert moved["peak"] == pytest.approx(baseline["peak"], abs=1e-9)
    assert algorithm.period_from(baseline, 0.62) == 3


def test_constant_exposure_is_not_a_period():
    measured = algorithm.classify([120.0] * 12, 0.62)
    assert measured["period"] is None
    assert measured["contrast"] == 0.0


def test_venue_equal_weighting_ignores_row_counts():
    ambiguous = [142.7, 36.7, 126.2, 86.2, 202.7, 129.4, 188.1, 87.0, 166.6, 103.6, 192.2, 96.1]
    snapshot = {"large": [read(SOLID[0], 2)] * 8 + [read(ambiguous, 2)] * 2,
                "small": [read(SOLID[0], 2)]}
    entries = selection.evaluate_snapshot(snapshot, [0.62, 0.8])
    low = entries["thresholds"][0.62]["venues"]
    assert low["large"]["accuracy"] == pytest.approx(1.0)
    assert low["small"]["accuracy"] == pytest.approx(1.0)
    high = entries["thresholds"][0.8]["venues"]
    assert high["large"]["accuracy"] == pytest.approx(0.8)
    assert high["small"]["accuracy"] == pytest.approx(1.0)
    assert entries["thresholds"][0.62]["macro_accuracy"] == pytest.approx(1.0)
    assert entries["thresholds"][0.8]["macro_accuracy"] == pytest.approx(0.9)
    assert set(entries["venues"]) == {"large", "small"}


def test_sole_leader_above_gate_is_signed():
    ambiguous = [142.7, 36.7, 126.2, 86.2, 202.7, 129.4, 188.1, 87.0, 166.6, 103.6, 192.2, 96.1]
    blind = {"a": [read(SOLID[0], 2), read(ambiguous, 6)],
             "b": [read(SOLID[1], 3), read(ambiguous, 6)]}
    entries = selection.evaluate_snapshot(blind, [0.6, 0.62, 0.7])
    decision = selection.compare(entries, [0.6, 0.62, 0.7], 0.62)
    assert decision["leader"] == 0.7
    assert decision["sole_leader"] is True
    assert decision["eligible"] is True
    assert decision["signed_threshold"] == 0.7


def test_higher_threshold_recovers_true_spacing():
    ambiguous = [142.7, 36.7, 126.2, 86.2, 202.7, 129.4, 188.1, 87.0, 166.6, 103.6, 192.2, 96.1]
    blind = {"a": [read(ambiguous, 6)], "b": [read(ambiguous, 6)]}
    entries = selection.evaluate_snapshot(blind, [0.62, 0.7, 0.8])
    decision = selection.compare(entries, [0.62, 0.7, 0.8], 0.62)
    assert decision["eligible"] is True
    assert decision["leader"] == 0.7
    assert decision["leader_accuracy"] == pytest.approx(1.0)


def test_tie_blocks_signing():
    rows = [read(SOLID[0], 2), read(SOLID[1], 3)]
    entries = selection.evaluate_snapshot({"a": rows, "b": rows}, [0.5, 0.6])
    decision = selection.compare(entries, [0.5, 0.6], 0.5)
    assert decision["eligible"] is False
    assert decision["code"] == "not_sole_leader"
    assert decision["tied_thresholds"] == [0.5, 0.6]


def test_leader_at_current_value_is_not_signed():
    ambiguous = [142.7, 36.7, 126.2, 86.2, 202.7, 129.4, 188.1, 87.0, 166.6, 103.6, 192.2, 96.1]
    rows = [read(ambiguous, 2)]
    entries = selection.evaluate_snapshot({"a": rows, "b": rows}, [0.62, 0.7])
    decision = selection.compare(entries, [0.7], 0.62)
    assert decision["leader"] == 0.62
    assert decision["eligible"] is False
    assert decision["code"] == "not_a_new_value"


def test_gate_blocks_weak_leader():
    weak = {"a": {"rows": 4, "correct": 2, "accuracy": 0.5},
            "b": {"rows": 4, "correct": 1, "accuracy": 0.25}}
    worse = {"a": {"rows": 4, "correct": 0, "accuracy": 0.0},
             "b": {"rows": 4, "correct": 0, "accuracy": 0.0}}
    scored = {"venue_equal": True, "venues": ["a", "b"],
              "thresholds": {0.45: {"threshold": 0.45, "venues": weak},
                             0.62: {"threshold": 0.62, "venues": worse}}}
    decision = selection.compare(scored, [0.45], 0.62)
    assert decision["leader"] == 0.45
    assert decision["code"] == "gate_not_met"
    assert decision["leader_accuracy"] == pytest.approx(0.375)
    assert decision["leader_accuracy"] < decision["gate"]


def test_candidate_values_are_bounded_and_deduplicated():
    assert selection.normalize_values([0.62, 0.620, 0.45]) == [0.45, 0.62]
    with pytest.raises(ValueError):
        selection.normalize_values([0.9])


def test_profiles_cover_candidate_grid():
    for threshold in selection.CANDIDATE_GRID:
        assert selection.LOWEST_THRESHOLD <= threshold <= selection.HIGHEST_THRESHOLD


def test_labels_publish_only_snapshot_entries():
    snapshot = {"a": [read(SOLID[1], 3)]}
    labels = selection.labels(snapshot)
    assert labels["a"][0]["expected_period"] == 3
    assert set(labels) == {"a"}
