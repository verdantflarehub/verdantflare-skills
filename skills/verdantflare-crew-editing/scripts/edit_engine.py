"""Local, frame-accurate edit compiler. All ranges are half-open."""

import hashlib
import json
import os
import re
import subprocess
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

FF = os.getenv("FFMPEG", "ffmpeg")
PROBE = os.getenv("FFPROBE", "ffprobe")
Frame = Annotated[int, Field(ge=0)]
Span = Annotated[list[Frame], Field(min_length=2, max_length=2)]
Key = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,119}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Selection(Strict):
    take: Key
    source: Span


class Effect(Strict):
    type: Literal["fade_in", "fade_out"]
    range: Span
    color: Literal["black"] = "black"


class Clip(Strict):
    id: Key
    selection: Key | None = None
    range: Span
    effects: list[Effect] = []
    black: bool = False


class Track(Strict):
    id: Key
    clips: Annotated[list[Clip], Field(min_length=1, max_length=128)]


class Transition(Strict):
    id: Key
    left: Key = Field(alias="from")
    to: Key
    type: Literal["cross_dissolve"]
    duration_frames: Annotated[int, Field(ge=2)]
    curve: Literal["linear"] = "linear"


class Audio(Strict):
    id: Key
    role: Literal["dialogue", "music"]
    take: Key
    source: Span
    start_sample: Frame = 0
    gain: Annotated[float, Field(ge=0, le=1)] = 1.0


class Timeline(Strict):
    id: Key
    revision: Annotated[int, Field(gt=0)]
    fps: Span
    sample_rate: Literal[48000]
    total_frames: Annotated[int, Field(gt=0, le=86400)]
    tracks: Annotated[list[Track], Field(min_length=1, max_length=1)]
    transitions: list[Transition] = []
    audio: Annotated[list[Audio], Field(max_length=2)] = []


class Edit(Strict):
    timeline: Timeline
    selections: dict[Key, Selection]


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def source(root, key):
    check(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,119}", key), "invalid media key")
    base = root / "media"
    path = base / key
    check(
        base.resolve() == base
        and path.resolve() == path
        and path.is_file()
        and path.suffix.lower() in {".mov", ".mp4", ".mkv", ".wav", ".flac"},
        "media unavailable",
    )
    return path


def inspect(root, key):
    path = source(root, key)
    run = subprocess.run(
        [
            PROBE,
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "mov,matroska,flac,wav",
            "-count_frames",
            "-show_streams",
            "-of",
            "json",
            str(path),
        ],
        check=False,
        capture_output=True,
        timeout=180,
    )
    check(run.returncode == 0, "probe failed")
    meta = {"sha256": digest(path)}
    for s in json.loads(run.stdout)["streams"]:
        if s["codec_type"] == "video" and "frames" not in meta:
            check(
                s["avg_frame_rate"] == s["r_frame_rate"] == "24/1",
                "expected 24 fps CFR",
            )
            meta.update(frames=int(s["nb_read_frames"]), size=[s["width"], s["height"]])
        elif s["codec_type"] == "audio" and "samples" not in meta:
            if (
                s["sample_rate"] == "48000"
                and s["time_base"] == "1/48000"
                and "duration_ts" in s
            ):
                meta.update(samples=int(s["duration_ts"]))
    return meta


def parse(doc):
    check(len(doc) < 500000, "project too large")

    class Loader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            result = super().construct_mapping(node, deep)
            check(len(result) == len(node.value), "duplicate key")
            return result

    return Edit.model_validate(yaml.load(doc, Loader=Loader))


def prepare(root, edit):
    t = edit.timeline
    check(t.fps == [24, 1], "expected 24/1")
    clips = t.tracks[0].clips
    ids = (
        [c.id for c in clips]
        + [x.id for x in t.transitions]
        + [a.id for a in t.audio]
        + [t.tracks[0].id]
    )
    check(len(ids) == len(set(ids)), "duplicate id")
    edges = {(x.left, x.to): x.duration_frames for x in t.transitions}
    check(len(edges) == len(t.transitions), "duplicate transition")
    media = {}

    def probe(key):
        if key not in media:
            media[key] = inspect(root, key)
        return media[key]

    size = None
    for i, c in enumerate(clips):
        start, end = c.range
        check(start < end and (i or start == 0), "invalid coverage")
        if i:
            prev = clips[i - 1]
            overlap = prev.range[1] - start
            check(
                start > prev.range[0]
                and end > prev.range[1]
                and overlap >= 0
                and overlap == edges.pop((prev.id, c.id), 0),
                "invalid overlap or gap",
            )
            check(i < 2 or start >= clips[i - 2].range[1], "triple overlap")
        check(c.black == (c.selection is None), "expected selection or black")
        if not c.black:
            sel = edit.selections.get(c.selection)
            check(sel is not None, "unknown selection")
            info = probe(sel.take)
            check("frames" in info, "missing video")
            size = size or info["size"]
            check(
                size == info["size"] and all(v % 2 == 0 for v in size),
                "need matching even dimensions",
            )
            a, b = sel.source
            check(b - a == end - start, "selection length mismatch")
            check(b <= info["frames"], f"{c.id} short by {b - info['frames']} frames")
        for fx in c.effects:
            a, b = fx.range
            check(a < b <= end - start, "effect outside clip")
    check(
        size and not edges and clips[-1].range[1] == t.total_frames,
        "incomplete timeline",
    )
    for a in t.audio:
        lo, hi = a.source
        check(
            lo < hi <= probe(a.take).get("samples", 0)
            and a.start_sample + hi - lo <= t.total_frames * 2000,
            "invalid audio range",
        )
    return media


def trace(edit, frame):
    t = edit.timeline
    check(0 <= frame < t.total_frames, "invalid frame")
    end = 0
    hits = []
    for c in t.tracks[0].clips:
        a, b = c.range
        if a <= frame < b:
            sel = edit.selections.get(c.selection)
            hits.append(
                dict(
                    clip=c.id,
                    take=sel.take if sel else None,
                    frame=sel.source[0] + frame - a if sel else None,
                    weight=1.0,
                )
            )
            if len(hits) == 2:
                w = (frame - a) / (end - a)
                hits[0]["weight"] = 1 - w
                hits[1]["weight"] = w
            end = b
    return hits


def compile_render(root, edit, media, window, out):
    t = edit.timeline
    lo, hi = window
    check(0 <= lo < hi <= t.total_frames, "invalid render range")
    width, height = next(i["size"] for i in media.values() if "size" in i)
    args = [FF, "-nostdin", "-v", "error", "-n", "-filter_complex_threads", "1"]
    filters = []
    current = ""
    last = 0
    index = 0

    def add(key):
        nonlocal index
        args.extend(
            [
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "mov,matroska,flac,wav",
                "-i",
                str(source(root, key)),
            ]
        )
        index += 1
        return index - 1

    for i, c in enumerate(t.tracks[0].clips):
        start, end = c.range
        if c.black:
            graph = f"color=black:s={width}x{height}:r=24,trim=end_frame={end - start}"
        else:
            s = edit.selections[c.selection]
            graph = f"[{add(s.take)}:v:0]trim=start_frame={s.source[0]}:end_frame={s.source[1]}"
        graph += ",format=yuv444p,setsar=1,settb=1/24,setpts=N"
        for fx in c.effects:
            a, b = fx.range
            graph += f",fade=t={fx.type[5:]}:s={a}:n={b - a}"
        filters.append(graph + f"[v{i}]")
        if i:
            overlap = last - start
            op = (
                f"xfade=transition=fade:duration={overlap / 24:.9f}:offset={start / 24:.9f}"
                if overlap
                else "concat=n=2:v=1:a=0"
            )
            filters.append(f"[{current}][v{i}]{op},settb=1/24,setpts=N[m{i}]")
            current = f"m{i}"
        else:
            current = "v0"
        last = end
    filters.append(
        f"[{current}]trim=start_frame={lo}:end_frame={hi},setpts=N,format=yuv420p[v]"
    )
    for i, a in enumerate(t.audio):
        start, end = a.source
        filters.append(
            f"[{add(a.take)}:a:0]atrim=start_sample={start}:end_sample={end},asetpts=N/SR/TB,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={a.gain},adelay={a.start_sample}S:all=1,apad=whole_len={t.total_frames * 2000}[a{i}]"
        )
    if t.audio:
        filters.append(
            "".join(f"[a{i}]" for i in range(len(t.audio)))
            + f"amix=inputs={len(t.audio)}:normalize=0,atrim=start_sample={lo * 2000}:end_sample={hi * 2000},asetpts=N/SR/TB[a]"
        )
    args += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-c:v",
        "libx264",
        "-crf",
        "16",
        "-r",
        "24",
    ]
    if t.audio:
        args += ["-map", "[a]", "-c:a", "aac", "-ar", "48000", "-b:a", "192k"]
    return args + ["-movflags", "+faststart", str(out)]
