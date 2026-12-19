#!/usr/bin/env python3
"""Validate lead-sheet JSON (score.raw.json / score.reviewed.json) against the Music YuE2 MCP contract."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def validate_lead_sheet(payload: Any, *, require_reviewed: bool = False) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[dict[str, Any]] = []
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_not_object"], "warnings": []}

    schema_version = str(payload.get("schema_version") or "").strip()
    if schema_version not in ("1.0", "score.v1"):
        errors.append("invalid_schema_version")

    stage = str(payload.get("score_stage") or "").strip().lower()
    if require_reviewed and stage != "reviewed":
        errors.append("score_stage_must_be_reviewed")

    duration = payload.get("duration_seconds")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or float(duration) <= 0:
        errors.append("invalid_duration_seconds")
        duration_f = 0.0
    else:
        duration_f = float(duration)

    bpm = payload.get("bpm")
    if isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or not (20.0 <= float(bpm) <= 300.0):
        errors.append("invalid_bpm")

    key = str(payload.get("key") or "").strip()
    if not key:
        errors.append("missing_key")

    beats = payload.get("beats")
    if not isinstance(beats, list) or not beats:
        errors.append("empty_beats")
    else:
        prev_b = -1.0
        for idx, b in enumerate(beats):
            v = b.get("time") if isinstance(b, dict) else b
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                errors.append(f"beats[{idx}]:not_numeric")
                continue
            vf = float(v)
            if duration_f > 0 and (vf < 0.0 or vf > duration_f + 1e-3):
                errors.append(f"beats[{idx}]:out_of_bounds")
            if vf <= prev_b:
                errors.append(f"beats[{idx}]:not_strictly_increasing")
            prev_b = vf

    notes = payload.get("notes")
    if not isinstance(notes, list) or not notes:
        errors.append("empty_notes")
    else:
        prev_onset = -1.0
        prev_pitch: int | None = None
        for idx, n in enumerate(notes):
            if not isinstance(n, dict):
                errors.append(f"notes[{idx}]:not_object")
                continue
            s, e, p = n.get("start"), n.get("end"), n.get("pitch")
            if (
                isinstance(s, bool)
                or isinstance(e, bool)
                or isinstance(p, bool)
                or not isinstance(s, (int, float))
                or not isinstance(e, (int, float))
                or not isinstance(p, int)
            ):
                errors.append(f"notes[{idx}]:invalid_types")
                continue
            sf, ef = float(s), float(e)
            if not (0 <= p <= 127) or sf < 0.0 or ef <= sf or (duration_f > 0 and ef > duration_f + 1e-3):
                errors.append(f"notes[{idx}]:out_of_bounds")
            if sf < prev_onset:
                errors.append(f"notes[{idx}]:not_monotonic")
            if prev_pitch is not None and abs(p - prev_pitch) >= 12:
                warnings.append({"type": "octave_jump", "index": idx, "time": round(sf, 3), "delta": p - prev_pitch})
            prev_onset = sf
            prev_pitch = p

    chords = payload.get("chords")
    if not isinstance(chords, list) or not chords:
        errors.append("empty_chords")
    else:
        prev_c = -1.0
        for idx, c in enumerate(chords):
            if not isinstance(c, dict):
                errors.append(f"chords[{idx}]:not_object")
                continue
            s, e, sym = c.get("start"), c.get("end"), str(c.get("symbol") or "").strip()
            if isinstance(s, bool) or isinstance(e, bool) or not isinstance(s, (int, float)) or not isinstance(e, (int, float)) or not sym:
                errors.append(f"chords[{idx}]:invalid_fields")
                continue
            sf, ef = float(s), float(e)
            if sf < 0.0 or ef <= sf or (duration_f > 0 and ef > duration_f + 1e-3):
                errors.append(f"chords[{idx}]:out_of_bounds")
            if sf <= prev_c:
                errors.append(f"chords[{idx}]:not_strictly_increasing")
            prev_c = sf

    return {
        "ok": not errors,
        "score_stage": stage or None,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "note_count": len(notes) if isinstance(notes, list) else 0,
            "chord_count": len(chords) if isinstance(chords, list) else 0,
            "beat_count": len(beats) if isinstance(beats, list) else 0,
            "bpm": bpm if isinstance(bpm, (int, float)) else None,
            "key": key or None,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("score_json", type=Path)
    parser.add_argument("--require-reviewed", action="store_true")
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.score_json.read_text(encoding="utf-8"))
        report = validate_lead_sheet(payload, require_reviewed=args.require_reviewed)
    except Exception as exc:
        report = {"ok": False, "errors": [f"{type(exc).__name__}:{exc}"], "warnings": []}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
