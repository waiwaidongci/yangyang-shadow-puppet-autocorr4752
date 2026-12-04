"""Synthetic photometer runs from six curtain sites."""
from math import cos, pi, sin
from random import Random


def sample_rows():
    rng = Random(62304)
    rows = []
    for index in range(180):
        venue = index // 30
        cue = index % 5
        expected = (2, 3, 4, 6, 3)[cue]
        actual = (3 if expected != 3 else 6) if index % 31 == 2 else expected
        phase = (index * 7 + cue) % 12
        contrast = 7 if index % 47 == 19 else 52
        for_readout = []
        for position in range(12):
            angle = 2 * pi * (position - phase) / actual
            luma = 130 + contrast * (0.8 * cos(angle) + 0.19 * sin(angle))
            for_readout.append(round(luma + rng.uniform(-2, 2), 3))
        rows.append({"id": f"projection-{index + 1:03d}", "venue": f"curtain-{venue + 1}",
                     "cue": f"cue-{cue + 1}", "phase_index": phase, "expected_period": expected,
                     **{f"luma{i:02d}": sample for i, sample in enumerate(for_readout, 1)}})
    return rows
