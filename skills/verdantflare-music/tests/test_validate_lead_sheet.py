from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_validator():
    script = Path(__file__).resolve().parents[1] / "scripts" / "validate_lead_sheet.py"
    spec = importlib.util.spec_from_file_location("validate_lead_sheet", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sample(stage: str = "reviewed") -> dict:
    return {
        "schema_version": "1.0",
        "score_stage": stage,
        "duration_seconds": 60.0,
        "bpm": 64.0,
        "key": "Bb:major",
        "beats": [0.0, 0.9375, 1.875],
        "notes": [
            {"start": 0.0, "end": 0.9, "pitch": 65},
            {"start": 0.95, "end": 1.8, "pitch": 77},
        ],
        "chords": [
            {"start": 0.0, "end": 4.0, "symbol": "Bb"},
            {"start": 4.0, "end": 8.0, "symbol": "Gm"},
        ],
    }


def test_validate_lead_sheet_positive_and_octave_warning() -> None:
    mod = _load_validator()
    rep = mod.validate_lead_sheet(_sample("reviewed"), require_reviewed=True)
    assert rep["ok"] is True
    assert rep["summary"]["note_count"] == 2
    assert len(rep["warnings"]) == 1
    assert rep["warnings"][0]["type"] == "octave_jump"


def test_validate_lead_sheet_rejects_raw_and_non_monotonic() -> None:
    mod = _load_validator()
    rep_raw = mod.validate_lead_sheet(_sample("raw"), require_reviewed=True)
    assert rep_raw["ok"] is False
    assert "score_stage_must_be_reviewed" in rep_raw["errors"]

    bad = _sample("reviewed")
    bad["beats"] = [0.0, 2.0, 1.0]
    rep_bad = mod.validate_lead_sheet(bad, require_reviewed=True)
    assert rep_bad["ok"] is False
    assert any("not_strictly_increasing" in e for e in rep_bad["errors"])
