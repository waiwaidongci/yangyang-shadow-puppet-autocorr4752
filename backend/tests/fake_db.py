"""A tiny in-memory stand-in for the statements the threshold-study model issues."""

import copy
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4


def unwrap(value):
    return value.obj if hasattr(value, "obj") else value


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


def _now():
    return datetime.now(timezone.utc)


class FakeConnection:
    def __init__(self, store):
        self.store = store

    def execute(self, statement, params=()):
        sql = " ".join(statement.split())
        store = self.store
        if "pg_advisory_xact_lock" in sql:
            return FakeResult([])
        if "nextval('threshold_seal_order')" in sql:
            store["order"] += 1
            return FakeResult([{"value": store["order"]}])
        if "INSERT INTO threshold_studies" in sql:
            (identifier, group, state, order, candidates, active, blind, tuning,
             snapshot, detail, digest, actor, key) = params
            candidates, blind, tuning = unwrap(candidates), unwrap(blind), unwrap(tuning)
            snapshot, detail = unwrap(snapshot), unwrap(detail)
            store["studies"].append({
                "id": identifier, "group_name": group, "state": state, "seal_order": order,
                "candidates": list(candidates), "active_threshold": active,
                "blind_venues": list(blind), "tuning_venues": list(tuning),
                "snapshot": copy.deepcopy(snapshot), "status_detail": copy.deepcopy(detail),
                "seal_sha256": digest, "sealed_by": actor, "sealed_at": _now(),
                "revealed_by": None, "revealed_at": None, "result": None,
                "signed_threshold": None, "request_key": key,
            })
            return FakeResult([{"id": identifier}])
        if "INSERT INTO threshold_ledger" in sql:
            study_id, threshold, digest, actor = params
            store["ledger"].append({"id": len(store["ledger"]) + 1, "study_id": study_id,
                                    "threshold": threshold, "seal_sha256": digest,
                                    "signed_by": actor, "signed_at": _now()})
            return FakeResult([])
        if "INSERT INTO audit_events" in sql:
            store["audit"].append({"action": params[1], "resource": params[2], "details": copy.deepcopy(params[3])})
            return FakeResult([])
        if "SELECT threshold, study_id, seal_sha256, signed_at FROM threshold_ledger" in sql:
            ledger = store["ledger"]
            return FakeResult([ledger[-1]] if ledger else [])
        if "SELECT threshold FROM threshold_ledger" in sql:
            ledger = store["ledger"]
            return FakeResult([{"threshold": ledger[-1]["threshold"]}] if ledger else [])
        if "FROM threshold_studies, jsonb_array_elements_text" in sql:
            field = "tuning_venues" if "tuning_venues" in sql.split("jsonb_array_elements_text(")[1][:20] else "blind_venues"
            revealed = "state='revealed'" in sql
            venues = set()
            for study in store["studies"]:
                if revealed and study["state"] != "revealed":
                    continue
                venues.update(study[field])
            return FakeResult([{"venue": venue} for venue in sorted(venues)])
        if "FROM threshold_studies WHERE sealed_by" in sql:
            actor, key = params
            found = [study for study in store["studies"]
                     if study["sealed_by"] == actor and study["request_key"] == key]
            return FakeResult(found[:1])
        if "UPDATE threshold_studies" in sql:
            if "state='revealed'" in sql:
                result, actor, signed, study_id = params
                result = unwrap(result)
                for study in store["studies"]:
                    if study["id"] == study_id and study["state"] == "sealed":
                        study.update(state="revealed", result=copy.deepcopy(result), revealed_by=actor,
                                     revealed_at=_now(), signed_threshold=signed)
                        return FakeResult([study])
                return FakeResult([])
            if "blind_venues=%s" in sql:
                snapshot, detail, state, blind, study_id = params
                snapshot, detail, blind = unwrap(snapshot), unwrap(detail), unwrap(blind)
                for study in store["studies"]:
                    if study["id"] == study_id:
                        study.update(snapshot=copy.deepcopy(snapshot), status_detail=copy.deepcopy(detail),
                                     state=state, blind_venues=list(blind))
                        return FakeResult([])
            raise AssertionError(f"Unhandled update: {sql}")
        if "SELECT * FROM threshold_studies WHERE id=%s" in sql:
            found = [study for study in store["studies"] if study["id"] == params[0]]
            return FakeResult(found)
        if "SELECT * FROM datasets WHERE id=%s" in sql:
            found = store["datasets"].get(params[0])
            return FakeResult([found] if found else [])
        if "FROM threshold_studies ORDER BY seal_order" in sql:
            return FakeResult(list(store["studies"]))
        if "SELECT id, dataset_id, parameters" in sql:
            return FakeResult([])
        raise AssertionError(f"Unhandled statement: {sql}")


class FakePool:
    def __init__(self):
        self.store = {"studies": [], "ledger": [], "audit": [], "datasets": {}, "order": 0}

    @contextmanager
    def connection(self):
        yield FakeConnection(self.store)
