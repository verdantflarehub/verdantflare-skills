#!/usr/bin/env python3
"""Compile shot intent against actual request references. No generation or network calls."""
import artifact_reuse
import copy
import re

GROUPS = (("image", "images", "Image"), ("video", "videos", "Video"), ("audio", "audios", "Audio"))


def h3_tag(kind, native, position, slot, mapping, used_tags):
    mapped = [row for row in mapping if row.get("artifact_id") == slot["artifact_id"]]
    tags = [row["tag"] for row in mapped]
    # A video may also supply its embedded audio, numbered by the service.
    media_type = "Picture" if kind == "image" else native
    primary = f"<{media_type} {position}>"
    if kind == "audio":
        primary_ok = len(tags) == 1 and bool(re.fullmatch(r"<Audio [1-9][0-9]*>", tags[0]))
    elif kind == "video":
        primary_ok = primary in tags and all(t == primary or re.fullmatch(r"<Audio [1-9][0-9]*>", t) for t in tags)
    else:
        primary_ok = tags == [primary]
    if not primary_ok or len(set(tags)) != len(tags) or used_tags.intersection(tags):
        raise ValueError(f"{kind} {position}: preflight tag does not match this reference")
    if any(row.get("purpose", slot["purpose"]) != slot["purpose"] for row in mapped):
        raise ValueError(f"{kind} {position}: preflight purpose changed")
    used_tags.update(tags)
    return " / ".join(tags)


def director_notes(entry):
    direction = entry.get("direction")
    if not isinstance(direction, dict):
        raise ValueError("signed shot direction required")
    notes = []
    if "dramatic_change" in direction:
        change = direction["dramatic_change"]
        if not isinstance(change, str) or not change.strip():
            raise ValueError("invalid signed scene change")
        notes.append("场次转折（本镜按下列节拍表演）　" + change)
    for label, key in (("镜头目的", "purpose"), ("机位／运镜", "camera"),
                       ("表演与对手反应", "performance"), ("声音与剪点", "edit")):
        value = direction.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("missing signed shot direction: " + key)
        notes.append(label + "　" + value)
    events = direction.get("events")
    if not isinstance(events, list):
        raise ValueError("signed ordered shot events required")
    readings = entry.get("reading_reviews", {})
    if not isinstance(readings, dict):
        raise ValueError("invalid signed reading reviews")
    seen = set()
    for event in events:
        if not isinstance(event, dict) or not all(isinstance(event.get(k), str) and event[k].strip()
                                                   for k in ("id", "description")) or event["id"] in seen:
            raise ValueError("invalid or repeated signed shot event")
        seen.add(event["id"])
        notes.append("本镜节拍　" + event["description"])
        if event["id"] in readings:
            review = readings[event["id"]]
            if not isinstance(review, dict) or not isinstance(review.get("observation"), str) or not review["observation"].strip():
                raise ValueError("missing signed beat observation")
            notes.append("本拍须看清　" + review["observation"])
    if readings.keys() - seen:
        raise ValueError("reading review outside signed events")
    return notes


def explicit_pairs(text):
    """Conservative check for legacy, free-text 'first A, then B' directions."""
    for sentence in re.split(r"[。！？；\n]", text):
        if re.search(r"不要|不能|禁止|并非|不是|[“”「」]", sentence):
            continue
        match = re.search(r"先([^，,]{2,60})[，,][^，,]{0,12}?(?:随后|然后|再|才)([^，,]{2,60})", sentence)
        if match:
            # Keep shared action fragments, independent of subject and 把 word order.
            def anchors(part):
                return {part[i:i+2] for i in range(len(part)-1)}
            a, b = map(anchors, match.groups())
            yield a - b, b - a


def check_beat_order(beats, sources):
    pairs = [pair for line in sources for pair in explicit_pairs(line)]
    for beat in beats:
        for first, second in explicit_pairs(beat):
            if any(first & b and second & a and not (first & a or second & b) for a, b in pairs):
                raise ValueError("beat order conflicts with signed performance")


def additional_beats(shot, direction):
    beats = shot.get("beats")
    if not isinstance(beats, list) or not beats or not all(isinstance(b, str) and b.strip() for b in beats):
        raise ValueError("ordered shot beats required")
    signed = [event["description"] for event in direction["events"]]
    # Adjacent events can intentionally undo each other. Compare each description
    # to the director's instruction, not to the preceding event.
    check_beat_order(signed, [direction["performance"]])
    if "acting_event_id" in shot:
        # Bind the acting choice to the director's existing event, not a free-text paraphrase.
        selected = [e["description"] for e in direction["events"] if e["id"] == shot["acting_event_id"]]
        if (len(selected) != 1 or signed.count(selected[0]) != 1 or beats != signed
                or any(line.splitlines() != [line] for line in signed)):
            raise ValueError("acting handoff: expected selected event and exact signed beat order")
        return []  # director_notes has already rendered each event with its reading.
    # Existing unbound shot packets can carry dialogue and other supplemental actions.
    # Reject explicit reversals, never guess a new order or discard an actor's line.
    known = set(signed)
    present = set(beats)
    if [b for b in beats if b in known] != [b for b in signed if b in present]:
        raise ValueError("beat order conflicts with signed events")
    check_beat_order((b for b in beats if b not in known), [direction["performance"], *signed])
    return beats


def reference_purpose(label, character, visible, offscreen, note, opening):
    """Derive the channel slot text and prompt label from this shot's direction."""
    if opening:
        # Local H3 anchors images[0] through image_guidance, not a reserved I2V purpose.
        return "写实起幅参考", "写实开场帧"
    if character in visible:
        label += "（本镜画内）"
    elif character in offscreen:
        label += "（本镜画外）"
    purpose = " ".join(filter(None, (label, note.strip())))
    return purpose, label


def seedance_dialogue(text):
    """Translate only H3 speech markup and leave action, speaker and line order intact."""
    def spoken(match):
        language, line = match.groups()
        if not language.strip() or not line.strip():
            raise ValueError("empty language or line in dialogue beat")
        return f"用{language.strip()}说“{line}”"

    rendered = re.sub(r"<d>\[([^\]\n<>]+)\][ \t]*((?:(?!</?d>).)*?)</d>", spoken, text, flags=re.DOTALL)
    if "<d>" in rendered or "</d>" in rendered:
        raise ValueError("incomplete dialogue markup in shot intent")
    return rendered


def compile_request(shot, template, preflight, imports, scene_index):
    """Compile a new request from a reviewed scene and the channel's actual imported inputs."""
    envelope = copy.deepcopy(template)
    request = envelope.get("arguments", envelope)
    removed = (request.keys() | envelope.keys()) & {"budget_limit", "budget_unit", "price_ceiling", "total_budget", "budget_per_call",
                "points", "platform_points", "budget", "quote_id", "approval", "approved",
                "approval_id", "budget_approved"}
    if removed:
        raise ValueError("unsupported_parameter: " + sorted(removed)[0] + ". Use video.budget")
    route = (request["route"], request["model"])
    profile = {"h3-fasth3": "fasth3-nvfp4", "h3-singularity": "du-0"}.get(request["route"])
    h3 = profile is not None and request["model"] == "minimax-h3-ref2va"
    if not h3 and route != ("fal", "bytedance-seedance-2.0-reference-to-video"):
        raise ValueError("no verified prompt dialect for selected route/model")
    if h3 and request.get("quality_profile") != profile:
        raise ValueError(f"{request['route']} production requires the {profile} profile")
    if not h3:
        incompatible = request.keys() & {"audio_guidance", "image_guidance", "image_guides", "quality_profile"}
        if incompatible or request.get("mode", "reference_to_video") != "reference_to_video":
            raise ValueError("incompatible Seedance reference-to-video parameters: " +
                             ", ".join(sorted(incompatible) or ["mode"]))
    if scene_index.get("version") != 3 or scene_index["book_sha256"] != shot["book_sha256"]:
        raise ValueError("director scene index v3 with matching review book required")
    if shot["id"] in scene_index.get("blocked_shots", {}):
        raise ValueError("shot inputs incomplete: " + ", ".join(scene_index["blocked_shots"][shot["id"]]))
    entry = scene_index["shots"][shot["id"]]
    timed = shot.get("requires_audio_timeline", False)
    if not isinstance(timed, bool):
        raise ValueError("requires_audio_timeline must be a boolean")
    sound = entry.get("sound", {})
    timeline_key = sound.get("timeline_source")
    if timed or timeline_key is not None:
        refs = request["references"]
        if not (h3 and request.get("audio_guidance") == "timeline"
                and len(refs.get("audios", [])) == 1 and not refs.get("videos")):
            raise ValueError("this shot requires the original audio timeline and a timing-capable route")
    if timeline_key is not None:
        source = sound["sources"][timeline_key]
        audio_id = request["references"]["audios"][0]["artifact_id"]
        if not any(row["artifact_id"] == audio_id and row["sha256"] == source["sha256"] for row in imports):
            raise ValueError("audio input differs from director's signed timeline source")
    direction = director_notes(entry)
    expected = entry["references"]
    camera = entry["camera"]
    prop_states = entry.get("prop_continuity")
    if "prop_continuity" in entry:
        prop_keys = {key for key, asset in expected.items() if asset["role"] == "prop"}
        if (not isinstance(prop_states, dict) or set(prop_states) != prop_keys
                or any(not isinstance(text, str) or not text.strip() for text in prop_states.values())):
            raise ValueError("prop continuity must match the signed shot references")
    purpose_by_key = {}
    for key, item in expected.items():
        role = item["role"]
        if role in {"camera_frame", "lighting"}:
            if item.get("camera_id") != camera or item.get("space_sha256") != entry["space_sha256"]:
                raise ValueError("camera or space revision changed: " + key)
            if role == "lighting":
                purpose_by_key[key] = f"机位 {camera} 的照明预览，参照主光来向、阴影与人物受光"
            else:
                purpose_by_key[key] = f"机位 {camera} 的空间画框，参照方位、透视与遮挡"
        elif role == "prop":
            purpose_by_key[key] = f"当场道具 {key} 的形态与状态"
            if prop_states is not None:
                purpose_by_key[key] += "　本镜道具状态　" + prop_states[key]
        else:
            roles = {"cast_sheet": "角色板，从左至右依次为本人面部、当场定妆全身、正面、侧面、背面。五格属于同一人", "identity": "面部身份", "wardrobe": "当场服装与妆造",
                     "body_board": "全身造型三视图（正面、侧面、背面）。各格展示同一角色的不同观察角度，按本镜画内名单安排人物，按本镜机位和分镜构图", "body_view": "当场造型的全身方位 " + item.get("angle", "")}
            purpose_by_key[key] = item["character_id"] + "的" + roles[role]
    if expected.get(entry.get("lighting_preview"), {}).get("role") != "lighting":
        raise ValueError("matching lighting preview required")
    if not entry["camera_frames"] or any(expected.get(k, {}).get("role") != "camera_frame"
                                         for k in entry["camera_frames"]):
        raise ValueError("matching camera frames required")
    visible, offscreen = set(entry["actors"]), set(entry["offscreen_cast"])
    if visible & offscreen or visible | offscreen != set(entry["narrative_cast"]):
        raise ValueError("narrative cast differs from signed shot roster")
    intents = []
    for person, bio in entry["narrative_cast"].items():
        if not (re.fullmatch(r"[a-f0-9]{64}", bio.get("biography_sha256", "")) and
                bio.get("revision", "").strip() and bio.get("scene_intent", "").strip()):
            raise ValueError("biography or scene intention missing: " + person)
        where = "画内" if person in visible else "仅画外参与"
        intents.append(f"{person}（{where}）　{bio['scene_intent']}")
    for row in imports:
        ident = row.get("artifact_id")
        if not isinstance(ident, str) or not re.fullmatch("vfa1_" + artifact_reuse.UUID7, ident):
            raise ValueError("shot inputs require fixed Artifact versions")
    rows = {row["artifact_id"]: row for row in imports}
    if len(rows) != len(imports) or len({row["key"] for row in imports}) != len(imports):
        raise ValueError("ambiguous import records")
    definitions, retentions = [], []
    mapping = preflight.get("reference_mapping", [])
    used_tags = set()
    used_keys = set()
    first = shot.get("first_frame_sha256")
    guidance = request.get("image_guidance", "reference")
    if guidance not in {"first_frame", "reference"} or bool(first) != (h3 and guidance == "first_frame"):
        raise ValueError("requested first frame and route guidance differ")
    if first and (request["references"].get("videos") or not request["references"].get("images")):
        raise ValueError("first-frame mode needs an opening image and no video input")
    opening_light = entry.get("opening_lighting")
    if opening_light is not None and (opening_light != entry["lighting_preview"] or not first):
        raise ValueError("signed opening lighting needs its first-frame slot")
    notes = shot.get("reference_notes", {})
    if not isinstance(notes, dict) or any(not isinstance(v, str) for v in notes.values()):
        raise ValueError("reference_notes must map input keys to text")
    for kind, plural, native in GROUPS:
        for i, slot in enumerate(request["references"].get(plural, [])):
            row = rows[slot["artifact_id"]]
            key = row["key"]
            if key in used_keys:
                raise ValueError("duplicate reference input: " + key)
            used_keys.add(key)
            retention = notes.get(key, "").strip()
            if key in expected:
                if kind != "image" or expected[key]["sha256"] != row["sha256"]:
                    raise ValueError("reviewed asset or image slot changed: " + key)
                retention = " ".join(filter(None, (purpose_by_key[key], retention)))
            if key == entry["lighting_preview"] and "lighting" in entry["direction"]:
                lighting = entry["direction"]["lighting"]
                if not isinstance(lighting, str) or not lighting.strip():
                    raise ValueError("invalid signed lighting direction")
                retention += "　" + lighting
            is_opening = bool(first) and kind == "image" and i == 0
            if is_opening:
                if (row["sha256"] != first or (key in expected and key != opening_light)
                        or (opening_light is not None and key != opening_light)):
                    raise ValueError("slot zero requires the reviewed photographic opening frame")
                retention = "写实开场帧，第零帧以此构图与人物姿态起步。" + retention
            elif slot["purpose"] in {"first_frame", "last_frame"}:
                raise ValueError("soft reference cannot claim a first or last frame")
            else:
                if not retention.strip():
                    raise ValueError("missing reference intent: " + key)
                retention = "参考用途　" + retention
            if not re.fullmatch(r"[a-f0-9]{64}", row["sha256"]) or not slot["purpose"].strip():
                raise ValueError("missing import digest or purpose: " + key)
            position = i + 1
            tag = (h3_tag(kind, native, position, slot, mapping, used_tags)
                   if h3 else f"@{native}{position}")
            opening_role = (is_opening and request["route"] == "h3-singularity"
                            and slot["purpose"] == "first_frame"
                            and len(request["references"]["images"]) == 1
                            and not request["references"].get("audios"))
            slot["purpose"], definition = reference_purpose(
                purpose_by_key.get(key, native + " reference"), expected.get(key, {}).get("character_id"),
                visible, offscreen, notes.get(key, ""), is_opening)
            if opening_role:
                # Keep the preflight role on the wire and the description in the prompt.
                slot["purpose"] = "first_frame"
            definitions.append(f"{tag} {definition}")
            retentions.append(f"{tag} {retention}")
    missing_notes = notes.keys() - used_keys
    if missing_notes:
        raise ValueError("reference notes have no input slot: " + ", ".join(sorted(missing_notes)))
    missing = expected.keys() - used_keys
    if "review_only" in shot:
        # Explicitly signed H3 first-frame shots may keep the design sources
        # in the review packet. Never label them as model inputs.
        reviewed = shot["review_only"]
        if (not first or not h3 or not isinstance(reviewed, dict) or reviewed.keys() != missing
                or any(reviewed[k].get("sha256") != expected[k]["sha256"] for k in missing)):
            raise ValueError("first-frame review sources differ from signed scene inputs")
    elif missing:
        raise ValueError("missing scene inputs: " + ", ".join(sorted(missing)))
    used_ids = {record["artifact_id"] for record in imports if record["key"] in used_keys}
    if h3 and {item["artifact_id"] for item in mapping} != used_ids:
        raise ValueError("preflight and request reference identities differ")
    extra = additional_beats(shot, entry["direction"])
    detail = "\n".join(direction + intents + extra + shot.get("styles", []))
    sections = [("subject_definitions", "\n".join(definitions)), ("summary", shot["summary"]),
                ("retention_analysis", "\n".join(retentions)), ("detailed_description", detail),
                ("overall_soundscape", shot["sound"]), ("non_diegetic_music", shot["music"])]
    if not all(isinstance(value, str) and value.strip() for _, value in sections):
        raise ValueError("incomplete shot intent")
    if h3:
        request["prompt"] = "\n".join(f"{key}:\n{value}" for key, value in sections)
    else:
        request["prompt"] = seedance_dialogue("\n".join(
            [shot["summary"], *definitions, *retentions, detail, shot["sound"], shot["music"]]))
    return envelope
