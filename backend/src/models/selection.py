"""Seal, unblind and sign stripe-spacing thresholds, separated by theatre."""

import hashlib
import json
from uuid import uuid4

from psycopg.types.json import Jsonb

from src.database import pool
from src.domain import selection
from src.enums import StudyState
from src.errors import Problem
from src.models import audit, datasets


SUMMARY = ("id, group_name, state, seal_order, candidates, active_threshold, blind_venues, "
           "sealed_at, revealed_at, signed_threshold, status_detail, tuning_venues")
LOCK = 71929


def _digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
                          .encode()).hexdigest()


def _seal_digest(group, order, candidates, active, requested, blind, tuning, datasets_ids, snapshot):
    return _digest({"group": group, "order": order, "candidates": candidates,
                    "active_threshold": active, "requested_blind_venues": requested,
                    "blind_venues": blind, "tuning_venues": tuning,
                    "datasets": sorted(datasets_ids), "snapshot": snapshot})


def _tuning_venues(conn):
    rows = conn.execute(
        "SELECT DISTINCT value AS venue FROM threshold_studies, jsonb_array_elements_text(tuning_venues) AS value"
    ).fetchall()
    return {row["venue"] for row in rows}


def _revealed_venues(conn):
    rows = conn.execute(
        "SELECT DISTINCT value AS venue FROM threshold_studies, jsonb_array_elements_text(blind_venues) AS value "
        "WHERE state='revealed'"
    ).fetchall()
    return {row["venue"] for row in rows}


def _blind_venues_in_use(conn):
    rows = conn.execute(
        "SELECT DISTINCT value AS venue FROM threshold_studies, jsonb_array_elements_text(blind_venues) AS value"
    ).fetchall()
    return {row["venue"] for row in rows}


def _ordered(identifiers):
    return sorted({str(identifier): identifier for identifier in identifiers}.values(), key=str)


def _append(conn, snapshot, blind, dataset_ids):
    """Copy blind-venue rows into the sealed snapshot; never touch labels after sealing."""
    added = []
    for dataset_id in _ordered(dataset_ids):
        record = datasets.retrieve(conn, dataset_id)
        if record is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        for row in record["rows"]:
            if row["venue"] not in blind:
                continue
            existing = {entry["id"] for entry in snapshot.get(row["venue"], [])}
            if row["id"] in existing:
                raise Problem(409, "duplicate_observation",
                              f"Observation {row['id']} was already sealed for {row['venue']}.")
            readings = [float(row[f"luma{position:02d}"]) for position in range(1, 13)]
            snapshot.setdefault(row["venue"], []).append({
                "dataset_id": str(record["id"]), "id": row["id"], "cue": row["cue"],
                "expected_period": row["expected_period"], "readings": readings,
            })
        added.append(str(record["id"]))
    return snapshot, added


def _status(blind, snapshot, detail):
    absent = sorted(venue for venue in blind if not snapshot.get(venue))
    detail = {**detail, "missing_venues": absent}
    if len(blind) < selection.MIN_BLIND_VENUES:
        detail["note"] = "Too few unrevealed blind theatres remain; wait for supplementary collection."
        return "awaiting_collection", detail
    if absent:
        detail["note"] = "Blind theatres without observations yet; collect and append them."
        return "awaiting_collection", detail
    return "sealed", detail


def _item(record):
    return {"id": record["id"], "group": record["group_name"], "state": record["state"],
            "seal_order": record["seal_order"], "sealed_at": record["sealed_at"],
            "revealed_at": record["revealed_at"], "candidates": record["candidates"],
            "active_threshold": record["active_threshold"], "blind_venues": record["blind_venues"],
            "signed_threshold": record["signed_threshold"], "status_detail": record["status_detail"]}


def _detail(record):
    return {**_item(record), "tuning_venues": record["tuning_venues"],
            "seal_sha256": record["seal_sha256"], "result": record["result"]}


def _fetch(conn, study_id):
    record = conn.execute("SELECT * FROM threshold_studies WHERE id=%s", (study_id,)).fetchone()
    if record is None:
        raise Problem(404, "study_missing", "Threshold study was not found.")
    return record


def _active_default(conn):
    row = conn.execute("SELECT threshold FROM threshold_ledger ORDER BY id DESC LIMIT 1").fetchone()
    return row["threshold"] if row else selection.DEFAULT_ACTIVE


def _request_matches(prior, data, candidates, requested):
    recorded = prior["status_detail"]
    return (prior["candidates"] == candidates and prior["group_name"] == data.group
            and recorded.get("requested_blind_venues") == requested
            and recorded.get("requested_datasets") == sorted(str(dataset_id) for dataset_id in _ordered(data.dataset_ids))
            and (data.active_threshold is None
                 or prior["active_threshold"] == round(data.active_threshold, 3)))


def seal(data, actor_id, key):
    """Freeze candidates, the current value and blind theatres before labels are read."""
    candidates = selection.normalize_values(data.candidates)
    requested = sorted({venue.strip() for venue in data.blind_venues})
    dataset_ids = _ordered(data.dataset_ids)
    with pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
        if key is not None:
            prior = conn.execute(
                f"SELECT {SUMMARY} FROM threshold_studies WHERE sealed_by=%s AND request_key=%s",
                (actor_id, key),
            ).fetchone()
            if prior is not None:
                if not _request_matches(prior, data, candidates, requested):
                    raise Problem(409, "request_key_conflict", "Use a different idempotency key for this seal.")
                return _item(prior), False
        active = round(data.active_threshold, 3) if data.active_threshold is not None else _active_default(conn)
        declared_tuning = {venue.strip() for venue in data.tuning_venues}
        leaked = sorted(declared_tuning & (_blind_venues_in_use(conn) - _revealed_venues(conn)))
        if leaked:
            raise Problem(409, "tuning_overlaps_blind",
                          f"Still-sealed blind theatres cannot also be tuned on: {', '.join(leaked)}.")
        known_tuning = sorted(declared_tuning | _tuning_venues(conn))
        tuning_overlap = sorted(set(requested) & set(known_tuning))
        if tuning_overlap:
            raise Problem(409, "venue_not_blind",
                          f"These theatres already chose candidates: {', '.join(tuning_overlap)}.")
        revealed = _revealed_venues(conn)
        blind = sorted(set(requested) - revealed)
        short = set(revealed) & set(requested)

        detail = {"requested_datasets": sorted(str(dataset_id) for dataset_id in dataset_ids),
                  "requested_blind_venues": requested,
                  "excluded_venues": sorted(short)}
        snapshot, added = _append(conn, {}, set(blind), dataset_ids)
        state, detail = _status(blind, snapshot, detail)
        order = conn.execute("SELECT nextval('threshold_seal_order') AS value").fetchone()["value"]
        digest = _seal_digest(data.group, order, candidates, active, requested, known_tuning,
                              added, blind, snapshot)
        created = conn.execute(
            """INSERT INTO threshold_studies(id,group_name,state,seal_order,candidates,active_threshold,
            blind_venues,tuning_venues,snapshot,status_detail,seal_sha256,sealed_by,request_key)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (uuid4(), data.group, state, order, Jsonb(candidates), active, Jsonb(blind),
             Jsonb(known_tuning), Jsonb(snapshot), Jsonb(detail), digest, actor_id, key),
        ).fetchone()
        audit.record(conn, actor_id, "threshold.sealed", created["id"],
                     {"group": data.group, "candidates": candidates, "active_threshold": active,
                      "blind_venues": requested, "state": state, "seal_order": order})
        return _item(_fetch(conn, created["id"])), True


def collect(study_id, dataset_ids, actor_id, extra_venues=()):
    """Append supplementary theatres or observations to a seal that is still short."""
    with pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
        record = conn.execute("SELECT * FROM threshold_studies WHERE id=%s", (study_id,)).fetchone()
        if record is None:
            raise Problem(404, "study_missing", "Threshold study was not found.")
        if record["state"] == StudyState.REVEALED:
            raise Problem(409, "already_revealed", "Labels are already public; seal a new study.")
        if record["state"] == StudyState.SEALED:
            raise Problem(409, "already_sealed",
                          "This seal already has enough blind theatres; collection is closed.")
        blind = list(record["blind_venues"])
        detail = dict(record["status_detail"])
        additions = sorted({venue.strip() for venue in extra_venues} - set(blind))
        blocked = sorted(set(additions) & (_tuning_venues(conn) | _revealed_venues(conn)))
        if blocked:
            raise Problem(409, "venue_not_blind",
                          f"These theatres cannot join this seal: {', '.join(blocked)}.")
        blind = sorted(set(blind) | set(additions))
        snapshot, added = _append(conn, record["snapshot"], set(blind), list(dataset_ids))
        state, detail = _status(blind, snapshot, detail)
        detail["supplementary_datasets"] = sorted(set(detail.get("supplementary_datasets", [])) | set(added))
        conn.execute(
            "UPDATE threshold_studies SET snapshot=%s, status_detail=%s, state=%s, blind_venues=%s "
            "WHERE id=%s",
            (Jsonb(snapshot), Jsonb(detail), state, Jsonb(blind), study_id),
        )
        audit.record(conn, actor_id, "threshold.collected", study_id,
                     {"datasets": added, "added_venues": additions, "state": state})
        return _item(_fetch(conn, study_id)), state


def reveal(study_id, actor_id):
    """Unblind once; retries return the same scores and signing decision."""
    with pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
        record = conn.execute("SELECT * FROM threshold_studies WHERE id=%s", (study_id,)).fetchone()
        if record is None:
            raise Problem(404, "study_missing", "Threshold study was not found.")
        if record["state"] == StudyState.REVEALED:
            return _detail(record), False
        if record["state"] != StudyState.SEALED:
            raise Problem(409, "awaiting_collection",
                          "Blind theatres still need observations before this seal can be unblinded.")
        evaluated = sorted(set(record["candidates"]) | {record["active_threshold"]})
        entries = selection.evaluate_snapshot(record["snapshot"], evaluated)
        decision = selection.compare(entries, record["candidates"], record["active_threshold"])
        result = {"scores": selection.public_scores(entries),
                  "labels": selection.labels(record["snapshot"]),
                  "decision": decision}
        signed = decision.get("signed_threshold")
        updated = conn.execute(
            """UPDATE threshold_studies SET state='revealed', result=%s, revealed_by=%s,
            revealed_at=now(), signed_threshold=%s WHERE id=%s AND state='sealed' RETURNING *""",
            (Jsonb(result), actor_id, signed, study_id),
        ).fetchone()
        if updated is None:
            return _detail(_fetch(conn, study_id)), False
        if signed is not None:
            conn.execute(
                """INSERT INTO threshold_ledger(study_id,threshold,seal_sha256,signed_by)
                VALUES (%s,%s,%s,%s) ON CONFLICT(study_id) DO NOTHING""",
                (study_id, signed, record["seal_sha256"], actor_id),
            )
        audit.record(conn, actor_id, "threshold.revealed", study_id,
                     {"signed_threshold": signed, "eligible": decision["eligible"], "code": decision["code"]})
        return _detail(updated), True


def detail(study_id):
    with pool.connection() as conn:
        record = _fetch(conn, study_id)
        if record["state"] != StudyState.REVEALED:
            return _detail({**record, "result": None})
        return _detail(record)


def current_value():
    with pool.connection() as conn:
        row = conn.execute(
            "SELECT threshold, study_id, seal_sha256, signed_at FROM threshold_ledger ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return {"threshold": row["threshold"] if row else selection.DEFAULT_ACTIVE,
            "study_id": row["study_id"] if row else None,
            "seal_sha256": row["seal_sha256"] if row else None,
            "signed_at": row["signed_at"] if row else None,
            "source": "ledger" if row else "default"}


def list_studies(state, limit, offset):
    statement = f"SELECT {SUMMARY} FROM threshold_studies"
    condition = " WHERE state=%s" if state is not None else ""
    args = () if state is None else (state,)
    with pool.connection() as conn:
        rows = conn.execute(statement + condition + " ORDER BY seal_order, id LIMIT %s OFFSET %s",
                            (*args, limit, offset)).fetchall()
    return [_item(row) for row in rows]
