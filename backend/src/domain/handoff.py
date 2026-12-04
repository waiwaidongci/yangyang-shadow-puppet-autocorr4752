"""Allocate a fresh alignment pass per affected cue, sharing the theater rota."""
from collections import Counter, defaultdict


_ACTIONS = {"exposure": "remeasure_screen_exposure", "spacing": "align_stripe_spacing_stencil", "origin": "rotate_cue_origin"}
_PRIORITY = {"exposure": 0, "spacing": 1, "origin": 2}


def plan(records, capacity):
    ordered = sorted((row for row in records if row["review"]),
                     key=lambda row: (_PRIORITY[row["reason"]], -abs(row["shift_sectors"]), row["id"]))
    unique = {}
    for row in ordered:
        unique.setdefault((row["venue"], row["cue"]), row)
    queues = defaultdict(list)
    for row in unique.values():
        queues[row["venue"]].append(row)
    choices = []
    while len(choices) < capacity:
        ready = [group for group in queues.values() if group]
        if not ready:
            break
        selected = min(ready, key=lambda group: (_PRIORITY[group[0]["reason"]], len(group), group[0]["venue"]))
        for group in [selected, *(g for g in ready if g is not selected)]:
            row = group.pop(0)
            choices.append(row)
            if len(choices) >= capacity:
                break
    items = [{"id": row["id"], "venue": row["venue"], "cue": row["cue"],
              "action": _ACTIONS[row["reason"]], "check_period": row["planned_period"],
              "rotate_sectors": row["shift_sectors"] if row["reason"] == "origin" else 0}
             for row in choices]
    return {"items": items, "capacity_unit": "one_venue_cue_alignment_pass",
            "operations_by_venue": dict(Counter(row["venue"] for row in items)),
            "deferred_cues": [f"{venue}:{row['cue']}" for venue, group in queues.items() for row in group]}
