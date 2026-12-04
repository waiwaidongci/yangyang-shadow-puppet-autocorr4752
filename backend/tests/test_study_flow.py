import json
from uuid import uuid4

import pytest

from src.domain import selection
from src.errors import Problem
from src.models import selection as studies


@pytest.fixture()
def pool(monkeypatch):
    from tests.fake_db import FakePool
    fake = FakePool()
    monkeypatch.setattr(studies, "pool", fake)
    return fake


def dataset(pool, rows, name="batch"):
    identifier = uuid4()
    pool.store["datasets"][identifier] = {
        "id": identifier, "name": name, "checksum": "0" * 64, "row_count": len(rows),
        "rows": rows, "created_by": None, "created_at": None,
    }
    return identifier


def blind_rows(venues, ambiguous):
    from math import cos, pi
    rows = []
    for venue in venues:
        for period in (2, 3, 4, 6):
            readings = [130 + 52 * cos(2 * pi * index / period) for index in range(12)]
            rows.append(readings_row(venue, f"{venue}-{period}", period, readings))
        rows.append(readings_row(venue, f"{venue}-x", 6, ambiguous))
    return rows


def readings_row(venue, identifier, period, readings):
    return {"id": identifier, "venue": venue, "cue": "cue-1", "phase_index": 0,
            "expected_period": period,
            **{f"luma{position:02d}": value for position, value in enumerate(readings, 1)}}


AMBIGUOUS = [138.8, 242.5, 105.3, 167.9, 54.7, 172.5, 85.7, 176.4, 43.8, 127.6, 46.4, 198.4]


def seal_request(venue_ids):
    return type("Request", (), {
        "group": "tour-14", "dataset_ids": venue_ids, "candidates": [0.55, 0.62, 0.65, 0.7],
        "active_threshold": 0.62, "blind_venues": ["v1", "v2"], "tuning_venues": [],
    })()


def test_seal_reveal_signs_sole_leader(pool):
    batch = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS))
    sealed, created = studies.seal(seal_request([batch]), uuid4(), "k1")
    assert created is True and sealed["state"] == "sealed"
    assert sealed["blind_venues"] == ["v1", "v2"]
    revealed, first = studies.reveal(sealed["id"], uuid4())
    assert first is True
    assert revealed["signed_threshold"] == 0.7
    result = revealed["result"]
    assert result["decision"]["code"] == "ok"
    assert result["scores"]["venue_equal"] is True
    current = studies.current_value()
    assert current["threshold"] == 0.7 and current["source"] == "ledger"


def test_retry_does_not_sign_twice(pool):
    batch = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS))
    actor = uuid4()
    sealed, created = studies.seal(seal_request([batch]), actor, "k1")
    again, created_again = studies.seal(seal_request([batch]), actor, "k1")
    assert created_again is False and again["id"] == sealed["id"]
    studies.reveal(sealed["id"], actor)
    second, changed = studies.reveal(sealed["id"], actor)
    assert changed is False
    assert len(pool.store["ledger"]) == 1
    assert second["signed_threshold"] == 0.7


def test_labels_hidden_until_reveal(pool):
    batch = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS))
    sealed, _ = studies.seal(seal_request([batch]), uuid4(), None)
    before = studies.detail(sealed["id"])
    assert before["result"] is None
    assert "labels" not in json.dumps(before, default=str)
    after = studies.reveal(sealed["id"], uuid4())[0]
    assert after["result"]["labels"]["v1"][0]["expected_period"] == 2


def test_second_seal_excludes_revealed_venues_and_waits(pool):
    first = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS), "first")
    sealed, _ = studies.seal(seal_request([first]), uuid4(), None)
    studies.reveal(sealed["id"], uuid4())
    second = dataset(pool, blind_rows(["v1", "v2", "v3"], AMBIGUOUS), "second")
    request = seal_request([second])
    request.blind_venues = ["v1", "v2"]
    waiting, _ = studies.seal(request, uuid4(), None)
    assert waiting["state"] == "awaiting_collection"
    assert waiting["status_detail"]["excluded_venues"] == ["v1", "v2"]
    third = dataset(pool, blind_rows(["v3", "v4"], AMBIGUOUS), "third")
    filled, _ = studies.collect(waiting["id"], [third], uuid4(), ["v3", "v4"])
    assert filled["state"] == "sealed"
    assert filled["blind_venues"] == ["v3", "v4"]


def test_two_seals_can_share_an_unrevealed_venue(pool):
    batch = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS))
    first, _ = studies.seal(seal_request([batch]), uuid4(), None)
    second = seal_request([batch])
    second.blind_venues = ["v1", "v3"]
    dataset(pool, blind_rows(["v3"], AMBIGUOUS), "third")
    third_batch = [identifier for identifier, record in pool.store["datasets"].items()
                   if record["name"] == "third"]
    second.dataset_ids = [batch, *third_batch]
    sealed, _ = studies.seal(second, uuid4(), None)
    assert sealed["state"] == "sealed"
    assert first["blind_venues"] == ["v1", "v2"]
    assert sealed["blind_venues"] == ["v1", "v3"]


def test_first_sealed_batch_keeps_its_venue_list(pool):
    """A seal taken before a reveal is scored on its original list."""
    batch = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS))
    early, _ = studies.seal(seal_request([batch]), uuid4(), None)
    studies.reveal(early["id"], uuid4())
    late, _ = studies.seal(seal_request([batch]), uuid4(), None)
    assert late["state"] == "awaiting_collection"
    assert late["status_detail"]["excluded_venues"] == ["v1", "v2"]
    assert early["blind_venues"] == ["v1", "v2"]


def test_tuning_venue_cannot_be_blind(pool):
    batch = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS))
    request = seal_request([batch])
    request.tuning_venues = ["v1"]
    with pytest.raises(Problem) as error:
        studies.seal(request, uuid4(), None)
    assert error.value.code == "venue_not_blind"


def test_different_datasets_with_same_key_conflict(pool):
    first = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS), "first")
    second = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS), "second")
    actor = uuid4()
    studies.seal(seal_request([first]), actor, "k1")
    with pytest.raises(Problem) as error:
        studies.seal(seal_request([second]), actor, "k1")
    assert error.value.code == "request_key_conflict"


def test_request_key_conflict(pool):
    batch = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS))
    actor = uuid4()
    studies.seal(seal_request([batch]), actor, "k1")
    other = seal_request([batch])
    other.candidates = [0.6, 0.8]
    with pytest.raises(Problem) as error:
        studies.seal(other, actor, "k1")
    assert error.value.code == "request_key_conflict"


def test_awaiting_reveal_is_refused(pool):
    batch = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS))
    request = seal_request([batch])
    request.blind_venues = ["v9", "v10"]
    sealed, _ = studies.seal(request, uuid4(), None)
    with pytest.raises(Problem) as error:
        studies.reveal(sealed["id"], uuid4())
    assert error.value.code == "awaiting_collection"


def test_collect_fills_short_seal(pool):
    batch = dataset(pool, blind_rows(["v1", "v2"], AMBIGUOUS))
    request = seal_request([batch])
    request.blind_venues = ["v1", "v2", "v3"]
    dataset(pool, blind_rows(["v3"], AMBIGUOUS), "filled")
    short, _ = studies.seal(request, uuid4(), None)
    assert short["state"] == "awaiting_collection"
    filled_batch = [identifier for identifier, record in pool.store["datasets"].items()
                    if record["name"] == "filled"]
    filled, _ = studies.collect(short["id"], filled_batch, uuid4())
    assert filled["state"] == "sealed"
    assert filled["status_detail"]["missing_venues"] == []
