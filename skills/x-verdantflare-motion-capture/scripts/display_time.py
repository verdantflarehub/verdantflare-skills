"""Restore source display times for an embedded, baked K14 GLB."""

import json
import struct

import numpy as np


def display_clock(seconds, poses, count):
    seconds = np.asarray(seconds, float)
    indices = np.asarray(poses)
    if (
        seconds.ndim != 1
        or not np.isfinite(seconds).all()
        or count < 2
        or indices.shape != seconds.shape
        or indices.dtype.kind not in "iu"
        or len(indices) < count
        or indices[0] != 0
        or indices[-1] != count - 1
        or not np.isin(np.diff(indices), [0, 1]).all()
    ):
        raise ValueError("Expected every pose in sequence with optional repeats")
    relative = (seconds - seconds[0]).astype("<f4")
    if not np.isfinite(relative).all() or not (np.diff(relative) > 0).all():
        raise ValueError("Display times must increase at GLB precision")
    return relative, indices


def retime_baked(data, sample_times, seconds, poses, *, bridge_repeats=()):
    """Accept only the local exporter's dense float channels or constant pairs."""
    source = np.asarray(sample_times, float)
    times, indices = display_clock(seconds, poses, len(source))
    if len(bridge_repeats):
        # Keep original onsets. The player interpolates the omitted keys at
        # display time, including shortest-arc interpolation for rotations.
        selected = np.asarray(bridge_repeats)
        repeated = np.r_[False, indices[1:] == indices[:-1]]
        if (
            selected.ndim != 1
            or selected.dtype.kind not in "iu"
            or np.unique(selected).size != len(selected)
            or not np.isin(selected, indices[repeated]).all()
            or np.any(selected == indices[-1])
        ):
            raise ValueError("Select distinct repeated poses with a following pose")
        keep = ~(repeated & np.isin(indices, selected))
        times, indices = times[keep], indices[keep]
    if (
        source.ndim != 1
        or not (np.diff(source) > 0).all()
        or not np.isfinite(source).all()
    ):
        raise ValueError("Invalid sample clock")
    source = source - source[0]
    magic, version, size, length, kind = struct.unpack_from("<4sIII4s", data)
    if (magic, version, size, kind) != (b"glTF", 2, len(data), b"JSON"):
        raise ValueError("Expected GLB 2.0")
    meta = json.loads(data[20 : 20 + length])
    size, kind = struct.unpack_from("<I4s", data, 20 + length)
    blob = bytearray(data[28 + length :])
    (buffer,) = meta["buffers"]
    (animation,) = meta["animations"]
    if (
        kind != b"BIN\0"
        or size != len(blob)
        or "uri" in buffer
        or not animation["samplers"]
    ):
        raise ValueError("Expected a single embedded animation")
    views, access = meta["bufferViews"], meta["accessors"]

    def read(index, types):
        a = access[index]
        view = views[a["bufferView"]]
        if (
            a["componentType"] != 5126
            or a["type"] not in types
            or "sparse" in a
            or "byteStride" in view
            or view["buffer"] != 0
        ):
            raise ValueError("Expected tightly packed float animation")
        width = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[a["type"]]
        offset = a.get("byteOffset", 0)
        total = a["count"] * width
        if offset < 0 or offset + total * 4 > view["byteLength"]:
            raise ValueError("Unexpected accessor bounds")
        return (
            np.frombuffer(blob, "<f4", total, view.get("byteOffset", 0) + offset)
            .reshape(-1, width)
            .copy()
        )

    def append(values, kind):
        offset = len(blob)
        blob.extend(values.astype("<f4").tobytes())
        views.append(
            {"buffer": 0, "byteOffset": offset, "byteLength": len(blob) - offset}
        )
        a = {
            "bufferView": len(views) - 1,
            "type": kind,
            "componentType": 5126,
            "count": len(values),
        }
        if kind == "SCALAR":
            a.update(min=[0.0], max=[float(values[-1])])
        access.append(a)
        return len(access) - 1

    input_id = append(times, "SCALAR")
    for s in animation["samplers"]:
        if s.get("interpolation", "LINEAR") not in ("LINEAR", "STEP"):
            raise ValueError("Unsupported animation interpolation")
        clock = read(s["input"], ["SCALAR"])[:, 0]
        values = read(s["output"], ["VEC3", "VEC4"])
        if len(values) != len(clock) or not np.isfinite(values).all():
            raise ValueError("Mismatched or invalid animation samples")
        if (
            len(clock) == 2
            and len(source) > 2
            and np.allclose(values[0], values[1], atol=1e-6, rtol=0)
            and np.allclose(clock, source[[0, -1]], atol=1e-6, rtol=1e-6)
        ):
            s["input"] = append(times[[0, -1]], "SCALAR")
            continue
        elif len(clock) == len(source) and np.allclose(
            clock, source, atol=1e-6, rtol=1e-6
        ):
            rows = indices
        else:
            raise ValueError("Animation clock differs from the solve")
        if len(bridge_repeats) and s.get("interpolation") == "STEP":
            if not np.array_equal(values, np.broadcast_to(values[0], values.shape)):
                raise ValueError("Cannot bridge step animation")
        s["input"] = input_id
        s["output"] = append(values[rows], access[s["output"]]["type"])
    buffer["byteLength"] = len(blob)
    doc = json.dumps(meta, separators=(",", ":"), allow_nan=False).encode()
    doc += b" " * (-len(doc) % 4)
    return (
        struct.pack(
            "<4sIII4s", b"glTF", 2, 28 + len(doc) + len(blob), len(doc), b"JSON"
        )
        + doc
        + struct.pack("<I4s", len(blob), b"BIN\0")
        + blob
    )
