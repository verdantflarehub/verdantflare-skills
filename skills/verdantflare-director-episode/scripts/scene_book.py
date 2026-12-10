#!/usr/bin/env python3
"""Render the complete proposed scene book with verified, portable image references."""
import argparse
import hashlib
from io import BytesIO
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote
import zipfile


def label(value, key):
    text = value[key]
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"missing {key}")
    return text


def review_readings(shot, goals, assets, space, figure, rows):
    """Bind a director's required beats to inspected images for this setup."""
    reviews = shot.get("reading_reviews", {})
    if not isinstance(goals, dict) or not isinstance(reviews, dict):
        raise ValueError("逐拍可读性要求与核验须按事件登记")
    issues = []
    accepted = {}
    if set(reviews) - set(goals):
        issues.append("可读性核验含本镜未受派的事件")
    for event, question in goals.items():
        try:
            if event not in shot["events"] or not isinstance(question, str) or not question.strip():
                raise ValueError("须对应本镜的剧情事件与可见事实")
            rows.append(f"观众应读到 · {event} · {question}")
            item = reviews.get(event)
            if not isinstance(item, dict):
                raise ValueError("缺该事件的实际画格核验")
            if item.get("question") != question:
                raise ValueError("叙事目标已改变，须复核")
            seen = label(item, "observation")
            rows.append(f"画格观察 · {seen}")
            if item.get("board_sha256") != assets[shot["board"]]["sha256"] or (
                    item.get("camera_frame_sha256") != assets[shot["camera_frame"]]["sha256"]):
                raise ValueError("分镜或机位预览已换版，须复核")
            key = label(item, "evidence")
            if item.get("evidence_sha256") != assets[key]["sha256"]:
                raise ValueError("核验画格已换版")
            rows.append(figure(key, "coverage", camera_id=shot["camera_id"], space_sha256=space["sha256"]))
            if item.get("outcome") != "readable":
                raise ValueError(f"本项待补 · {seen}")
            accepted[event] = {"question": question, "observation": seen,
                               "evidence": key, "sha256": assets[key]["sha256"]}
        except (KeyError, ValueError, TypeError) as error:
            issues.append(f"{event} · {error}")
    return accepted, issues


def make_cast_sheet(actor, assets, media):
    from PIL import Image

    sheet = Image.new("RGB", (1500, 1000), "#f3f1ec")
    panels = {}
    sources = {"face": actor["face"], "costume": actor["look"],
               **{angle: actor["views"][angle] for angle in ("front", "side", "back")}}
    left = 0
    for label, key in sources.items():
        asset = assets[key]
        width = 450 if label in ("face", "costume") else 200
        with Image.open(BytesIO(media[asset["path"]])) as source:
            panel = source.convert("RGB")
            panel.thumbnail((width - 4, 980), Image.Resampling.LANCZOS)
            x = left + (width - panel.width) // 2
            y = (sheet.height - panel.height) // 2
            sheet.paste(panel, (x, y))
            panels[label] = {"asset": key, "source_sha256": asset["sha256"],
                             "bounds": [x, y, x + panel.width, y + panel.height]}
        left += width
    encoded = BytesIO()
    sheet.save(encoded, format="PNG")
    return encoded.getvalue(), panels


def verify_audio(data, path):
    decoder = shutil.which("ffmpeg")
    if not decoder:
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
            decoder = get_ffmpeg_exe()
        except (ImportError, RuntimeError, OSError) as error:
            raise ValueError(f"{path}: audio verification requires FFmpeg or imageio-ffmpeg") from error
    # Decode the same bytes that will enter the ZIP. cache permits seeking in container formats.
    command = [decoder, "-v", "error", "-xerror", "-abort_on", "empty_output",
               "-protocol_whitelist", "cache,pipe", "-read_ahead_limit", "-1",
               "-i", "cache:pipe:0", "-map", "0:a:0", "-f", "null", "-"]
    result = subprocess.run(command, input=data, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError(f"{path}: no decodable audio or damaged audio stream")


def scene_book(plan, root, *, check_readings=False):
    bind_references = plan.get("bind_references", False)
    if type(bind_references) is not bool:
        raise ValueError("bind_references must be boolean")
    if bind_references:
        try:
            from PIL import Image, ImageSequence
        except ImportError as error:
            raise ValueError("正式派镜需要 Pillow，请使用已安装 Pillow 的 Python 运行") from error
    decoded_audio = set()
    decoded_images = set()
    media = {}
    assets = plan["assets"]
    reference_digests = {}
    root = root.resolve()

    def attachment(asset, *, image=False, biography=False, sound=False):
        path = Path(label(asset, "path"))
        real = (root / path).resolve()
        if path.is_absolute() or ".." in path.parts or not real.is_relative_to(root):
            raise ValueError("expected in-project relative path")
        if path.as_posix() in {"project.review.md", "shot-references.json"}:
            raise ValueError(f"{path}: reserved review output name")
        previous_digest = reference_digests.get(path.as_posix())
        if previous_digest is not None and previous_digest != asset["sha256"]:
            raise ValueError(f"{path}: inconsistent attachment revisions")
        try:
            data = real.read_bytes()
        except OSError as error:
            raise ValueError(f"{path}: cannot read attachment ({error.strerror})") from error
        if hashlib.sha256(data).hexdigest() != asset["sha256"]:
            raise ValueError(f"{path}: changed reference bytes")
        if sound and bind_references and asset["sha256"] not in decoded_audio:
            verify_audio(data, path)
            decoded_audio.add(asset["sha256"])
        if biography:
            if not data.strip():
                raise ValueError(f"{path}: empty biography")
            if path.suffix.lower() in {".md", ".txt", ".markdown"}:
                try:
                    body = data.decode("utf-8-sig")
                except UnicodeDecodeError as error:
                    raise ValueError(f"{path}: unreadable biography text") from error
                if not body.strip() or "\x00" in body:
                    raise ValueError(f"{path}: empty or invalid biography text")
        if image:
            if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
                raise ValueError(f"{path}: inline image required")
            if bind_references and asset["sha256"] not in decoded_images:
                formats = ("PNG", "JPEG", "GIF", "WEBP")
                try:
                    with Image.open(BytesIO(data), formats=formats) as picture:
                        picture.verify()
                    with Image.open(BytesIO(data), formats=formats) as picture:
                        for frame in ImageSequence.Iterator(picture):
                            frame.load()
                except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
                    raise ValueError(f"{path}: image cannot be decoded") from error
                decoded_images.add(asset["sha256"])
        reference_digests[path.as_posix()] = asset["sha256"]
        media[path.as_posix()] = data
        return path

    def figure(asset_id, role, **bindings):
        asset = assets[asset_id]
        if asset["role"] != role:
            raise ValueError(f"{asset_id}: expected {role}")
        for key, expected in bindings.items():
            if asset.get(key) != expected:
                raise ValueError(f"{asset_id}: {key} differs from expected {expected}")
        path = attachment(asset, image=True)
        url = quote(path.as_posix(), safe="/-._~")
        caption = label(asset, "label").replace("[", "（").replace("]", "）")
        return f"[![{caption}]({url})]({url})\n\n{caption} · {asset_id} · {asset['sha256'][:12]}"

    scenes = plan["scenes"]
    if not scenes or [s["id"] for s in scenes] != plan["scene_order"] or len(set(plan["scene_order"])) != len(scenes):
        raise ValueError("scene coverage differs from the ordered script index")
    rows = [f"# {label(plan, 'title')} · 制作计划与审核记录",
            "## 1. 本轮方案", label(plan, "direction"), "全片场次　" + "、".join(plan["scene_order"])]
    if not bind_references:
        rows.append("历史提案。人物参考的归属与白模实际取景尚待绑定，当前可审核文字方案。")
    shot_ids = set()
    shot_inputs = {}
    blocked_shots = {}
    for i, scene in enumerate(scenes, 2):
        rows += [f"## {i}. {scene['id']}　{label(scene, 'title')}", label(scene, "dramatic_change"),
                 "进场　" + label(scene, "entry"), "离场　" + label(scene, "exit"),
                 "光线与材质　" + label(scene, "lighting"), "声音　" + label(scene, "sound")]
        cast = set()
        voice_only = set()
        actor_inputs = {}
        cast_issues = {}
        visual_issues = {}
        narrative = {}
        for actor in scene["cast"]:
            identity = label(actor, "id")
            if identity in cast:
                raise ValueError(f"duplicate cast member {identity}")
            cast.add(identity)
            actor_binding = {"character_id": identity} if bind_references else {}
            issues = []
            cast_issues[identity] = issues
            if bind_references:
                bio = actor.get("biography")
                if bio:
                    try:
                        path = attachment(bio, biography=True)
                        revision = label(bio, "revision")
                        if label(bio, "character_id") != identity:
                            raise ValueError(f"{identity}: biography belongs to a different character")
                        rows.append(f"{identity} · [角色小传 {revision}]({quote(path.as_posix())}) · {bio['sha256'][:12]}")
                    except (KeyError, ValueError, OSError) as error:
                        issues.append(f"{identity} 小传无效 · {error}")
                else:
                    issues.append(f"{identity} 缺少固定版本小传")
                situation = actor.get("scene_intent")
                if isinstance(situation, str) and situation.strip():
                    rows.append(f"{identity} 当场处境与行动 · {situation}")
                    if bio and not issues:
                        narrative[identity] = {"biography_path": path.as_posix(), "biography_sha256": bio["sha256"],
                                               "revision": revision,
                                               "scene_intent": situation}
                else:
                    issues.append(f"{identity} 缺少当场处境与行动")

            rows.append(f"**{identity}**　{label(actor, 'presence')} · {label(actor, 'continuity')}")
            if actor.get("voice_only", False) is True:
                voice_only.add(identity)
                rows.append("仅声音出场，脸与本场造型不适用。")
                continue
            try:
                rows += [figure(actor["face"], "identity", **actor_binding),
                         figure(actor["look"], "wardrobe", **actor_binding)]
                if bind_references:
                    actor_inputs[identity] = {"face": actor["face"], "look": actor["look"]}
                if bind_references and "packed_views_source" in actor and (
                        actor.get("pack_views") is not True or "body_views" not in actor):
                    raise ValueError(f"{identity}: 固定合图须同时提供当场三视图并启用拼图")
                if bind_references and "body_views" in actor:
                    views = actor["body_views"]
                    if not isinstance(views, dict) or set(views) != {"front", "side", "back"}:
                        raise ValueError(f"{identity}: 含头全身正侧背三视图需分别提供 front、side、back")
                    for angle in ("front", "side", "back"):
                        rows.append(figure(views[angle], "body_view", character_id=identity,
                                           look_id=actor["look"], angle=angle))
                    if len({assets[key]["sha256"] for key in views.values()}) != 3:
                        raise ValueError(f"{identity}: repeated body view bytes")
                    actor_inputs[identity]["views"] = views
                    if actor.get("pack_views") is True:
                        panels = []
                        for angle in ("front", "side", "back"):
                            with Image.open(BytesIO(media[assets[views[angle]]["path"]])) as panel:
                                panels.append(panel.convert("RGB"))
                        board = Image.new("RGB", (sum(p.width for p in panels), max(p.height for p in panels)), "white")
                        offset = 0
                        for panel in panels:
                            board.paste(panel, (offset, 0))
                            offset += panel.width
                        if "packed_views_source" in actor:
                            pinned = attachment(actor["packed_views_source"], image=True)
                            data = media[pinned.as_posix()]
                            with Image.open(BytesIO(data)) as existing:
                                if (existing.format != "PNG" or existing.mode != board.mode
                                        or existing.size != board.size or getattr(existing, "n_frames", 1) != 1
                                        or existing.tobytes() != board.tobytes()):
                                    raise ValueError(f"{identity}: 固定合图与当场正侧背三视图像素不符")
                        else:
                            output = BytesIO()
                            board.save(output, format="PNG")
                            data = output.getvalue()
                        digest = hashlib.sha256(data).hexdigest()
                        key = "body-board-" + digest
                        path = f"figures/{key}.png"
                        if key in plan["assets"] or path in {a["path"] for a in plan["assets"].values()}:
                            raise ValueError("generated board conflicts with source asset")
                        media[path] = data
                        actor_inputs[identity]["board"] = key
                        rows.append(f"[![{identity} 正侧背投送图]({path})]({path})")
            except (ValueError, KeyError, OSError) as error:
                if not bind_references:
                    raise
                actor_inputs.setdefault(identity, {})
                visual_issues[identity] = f"{identity} 视觉参考无效 · {error}"
        scene_prop_states = {}
        prop_issues = {}
        for prop in scene["props"]:
            key = prop["asset"]
            try:
                if key in scene_prop_states:
                    raise ValueError("同场重复登记道具")
                scene_prop_states[key] = label(prop, "continuity")
                rows += [scene_prop_states[key], figure(key, "prop")]
            except (ValueError, KeyError, OSError) as error:
                if not bind_references:
                    raise
                prop_issues[key] = f"道具 {key} · {error}"
        space = scene.get("space_source") or {}
        scene_issues = []
        space_binding = {"space_sha256": space.get("sha256")} if bind_references else {}
        for field, role, binding in (("floorplan", "space", {}), ("camera_plot", "cameras", space_binding),
                                     ("elevation", "elevation", space_binding), ("light_plot", "lighting", {})):
            try:
                rows.append(figure(scene[field], role, **binding))
            except (ValueError, KeyError, OSError) as error:
                if not bind_references:
                    raise
                scene_issues.append(f"{scene['id']} {field} · {error}")
        try:
            model = attachment(space)
            rows.append(f"[固定空间参考]({quote(model.as_posix())})　{label(space, 'purpose')}")
        except (ValueError, KeyError, OSError) as error:
            if not bind_references:
                raise
            scene_issues.append(f"{scene['id']} 固定空间参考 · {error}")
        if not scene["shots"]:
            raise ValueError(f"{scene['id']}: no shot coverage")
        covered = set()
        participants = set()
        events = scene["events"]
        if (check_readings or bind_references) and "reading_goals" not in scene:
            raise ValueError(f"{scene['id']}: 缺执行导演的逐镜可读性判定")
        reading_goals = scene.get("reading_goals", {})
        if not isinstance(reading_goals, dict) or set(reading_goals) - {s["id"] for s in scene["shots"]}:
            raise ValueError(f"{scene['id']}: 可读性要求的镜号无效")
        revision_holds = scene.get("revision_holds", {})
        if not isinstance(revision_holds, dict) or set(revision_holds) - {shot["id"] for shot in scene["shots"]}:
            raise ValueError(f"{scene['id']}: 返修清单须引用本场镜号")
        for shot in scene["shots"]:
            number = label(shot, "id")
            onscreen = shot["cast"]
            offscreen = shot.get("offscreen_cast", [])
            if bind_references and "offscreen_cast" not in shot:
                raise ValueError(f"{number}: declare offscreen cast, including an empty list")
            for roster in (onscreen, offscreen):
                if not isinstance(roster, list) or len(roster) != len(set(roster)) or not set(roster) <= cast:
                    raise ValueError(f"{number}: invalid cast for this scene")
            if voice_only.intersection(onscreen):
                raise ValueError(f"{number}: voice-only character appears in frame")
            if set(onscreen) & set(offscreen):
                raise ValueError(f"{number}: actor listed both in and out of frame")
            if number in shot_ids:
                raise ValueError(f"{number}: duplicate shot")
            shot_ids.add(number)
            participants.update(onscreen)
            participants.update(offscreen)
            if not isinstance(shot["events"], list) or not set(shot["events"]) <= events.keys():
                raise ValueError(f"{number}: unknown script event")
            covered.update(shot["events"])
            rows.append(f"**{number}**　{label(shot, 'purpose')}")
            issues = list(scene_issues)
            if number in revision_holds:
                hold = revision_holds[number]
                try:
                    if not isinstance(hold, dict):
                        raise ValueError("返修项须包含原委托、责任岗、审核依据和恢复条件")
                    task, owner, reason, resume = (label(hold, key) for key in ("task", "owner", "reason", "resume"))
                    path = attachment(hold["review"])
                    detail = f"{task} · {owner} · {reason} · 恢复条件：{resume}"
                    issues.append(f"{number} 待原委托复核 · {detail}")
                    rows.append(f"返修依据 · [{number}]({quote(path.as_posix())}) · {detail}")
                except (KeyError, TypeError, ValueError, OSError) as error:
                    issues.append(f"{number} 返修依据待补 · {error}")
                if not bind_references:
                    rows.extend(issues)
            try:
                rows.append(figure(shot["board"], "frame"))
            except (ValueError, KeyError, OSError) as error:
                if not bind_references:
                    raise
                issues.append(f"{number} 分镜图 · {error}")
            rows += [
                     "画内　" + ("、".join(onscreen) or "无人"), "画外参与　" + ("、".join(offscreen) or "无"),
                     "镜位／景别／运动　" + label(shot, "camera"),
                     "表演、对白与反应　" + label(shot, "performance"),
                     "听点与剪点　" + label(shot, "edit")]
            readings, reading_issues = review_readings(
                shot, reading_goals.get(number, {}), assets, space, figure, rows)
            issues.extend(reading_issues)
            if reading_issues and not bind_references:
                rows.extend(reading_issues)
            light_notes = "场次光线与材质　" + label(scene, "lighting")
            if "lighting" in shot:
                try:
                    shot_light = "本镜受光　" + label(shot, "lighting")
                    rows.append(shot_light)
                    light_notes += "　" + shot_light
                except ValueError as error:
                    if not bind_references:
                        raise
                    issues.append(f"{number} 本镜受光 · {error}")
            sound = {"scene": scene["sound"], "sources": {}, "issues": []}
            if "sound" in shot:
                try:
                    sound["shot"] = label(shot, "sound")
                    rows.append("本镜听点　" + sound["shot"])
                except ValueError as error:
                    sound["issues"].append(str(error))
            # A shot can add its own source without losing the shared room tone.
            for scope in (scene, shot):
                keys = scope.get("sound_sources", [])
                if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
                    sound["issues"].append("sound_sources 应为声音资产键列表")
                    continue
                for key in keys:
                    if key in sound["sources"]:
                        continue
                    try:
                        asset = assets[key]
                        if asset["role"] != "sound":
                            raise ValueError("expected sound asset")
                        purpose = label(asset, "label")
                        path = attachment(asset, sound=True)
                        sound["sources"][key] = {"path": path.as_posix(), "sha256": asset["sha256"], "label": purpose}
                        rows.append(f"声音参考　[{purpose}]({quote(path.as_posix())})")
                    except (ValueError, KeyError, OSError) as error:
                        sound["issues"].append(f"{key} · {error}")
            if "audio_timeline_source" in shot:
                key = shot["audio_timeline_source"]
                if not isinstance(key, str) or key not in sound["sources"]:
                    issues.append(f"{number} 同期驱动须引用本镜已核验的声音素材")
                else:
                    sound["timeline_source"] = key
                    rows.append("按原音轨驱动　" + sound["sources"][key]["label"] + " · " + sound["sources"][key]["sha256"])
            if sound["issues"]:
                rows.append("声音待补　" + "、".join(sound["issues"]))

            def shot_figure(key, role):
                try:
                    rows.append(figure(key, role, camera_id=label(shot, "camera_id"),
                                       space_sha256=space["sha256"]))
                except (ValueError, KeyError, OSError) as error:
                    issues.append(f"{number} {role} {key}: {error}")

            if bind_references or "camera_frame" in shot:
                shot_figure(shot.get("camera_frame"), "camera_frame")
            prop_ids = shot["props"] if bind_references else shot.get("props", [])
            if not isinstance(prop_ids, list):
                raise ValueError(f"{number}: expected a list of prop IDs")
            overrides = shot.get("prop_continuity", {})
            if (not isinstance(overrides, dict) or not set(overrides) <= set(prop_ids)
                    or any(not isinstance(text, str) or not text.strip() for text in overrides.values())):
                message = f"{number} 道具状态须对应本镜所用道具并说明位置或交接"
                if not bind_references:
                    raise ValueError(message)
                issues.append(message)
                overrides = {}
            prop_states = {key: overrides.get(key, scene_prop_states[key])
                           for key in prop_ids if key in scene_prop_states}
            for key, state in prop_states.items():
                rows.append(f"本镜道具 {key}　{state}")
            if bind_references:
                for key in prop_ids:
                    if key not in scene_prop_states and key not in prop_issues:
                        issues.append(f"{number}: prop outside this scene: {key}")
                    elif key in prop_issues:
                        issues.append(prop_issues[key])
                actors = {name: dict(actor_inputs[name]) for name in onscreen}
                actor_issues = [issue for person in [*onscreen, *offscreen]
                                for issue in cast_issues[person]]
                issues.extend(actor_issues)
                issues.extend(visual_issues[name] for name in onscreen if name in visual_issues)
                participants_here = [*onscreen, *offscreen]
                narrative_here = {person: dict(narrative[person]) for person in participants_here if person in narrative}
                shot_intents = shot.get("cast_intent", {})
                if (not isinstance(shot_intents, dict) or not set(shot_intents) <= set(participants_here)
                        or any(not isinstance(value, str) or not value.strip() for value in shot_intents.values())):
                    issues.append(f"{number} 分镜人物行动应对应本镜角色并填写具体意图")
                else:
                    for person, intent in shot_intents.items():
                        if person in narrative_here:
                            narrative_here[person]["scene_intent"] = intent
                            rows.append(f"{person} 本镜行动　{intent}")
                input_ids = []
                boards = {}
                sheet_modes = shot.get("cast_sheets", {})
                if not isinstance(sheet_modes, dict) or not set(sheet_modes) <= set(onscreen) or any(
                        mode not in ("sheet", "sheet_and_face") for mode in sheet_modes.values()):
                    issues.append(f"{number} 角色板需指定画内人物及其投送方式")
                    sheet_modes = {}
                seen_view_sets = {}
                for name, actor in actors.items():
                    if "face" not in actor or "look" not in actor:
                        continue
                    if "views" in actor:
                        angles = tuple(assets[actor["views"][a]]["sha256"] for a in ("front", "side", "back"))
                        if angles in seen_view_sets:
                            issues.append(f"{number} {seen_view_sets[angles]} 与 {name} 的三视图相同")
                        seen_view_sets[angles] = name
                    if name in sheet_modes and "views" in actor and name not in visual_issues:
                        data, panels = make_cast_sheet(actor, assets, media)
                        digest = hashlib.sha256(data).hexdigest()
                        key = "cast-sheet-" + digest
                        path = f"figures/{key}.png"
                        if key in assets or path in {item["path"] for item in assets.values()}:
                            issues.append(f"{number} {name} 角色板与原资产重名")
                            continue
                        actor.pop("board", None)
                        actor["cast_sheet"] = key
                        boards[key] = {"role": "cast_sheet", "character_id": name, "look_id": actor["look"],
                                       "sha256": digest, "panels": panels}
                        media[path] = data
                        rows.append(f"[![{name} 本镜角色板]({path})]({path})")
                        if sheet_modes[name] == "sheet_and_face":
                            input_ids.append(actor["face"])
                        continue
                    input_ids.extend([actor["face"], actor["look"]])
                    if "board" in actor:
                        key = actor["board"]
                        if key in boards:
                            owner = boards[key]["character_id"]
                            issues.append(f"{number} {owner} 与 {name} 的三视图合图相同，需核对各自的角色卡")
                            continue
                        boards[key] = {"role": "body_board", "character_id": name,
                                       "look_id": actor["look"], "sha256": key.removeprefix("body-board-"),
                                       "source_views": {a: assets[k]["sha256"] for a,k in actor["views"].items()}}
                    else:
                        input_ids.extend(actor.get("views", {}).values())
                frames = [shot.get("camera_frame"), *shot.get("camera_keyframes", [])]
                for key in frames[1:]:
                    shot_figure(key, "camera_frame")
                for person in onscreen:
                    if "views" not in actor_inputs[person] and person not in visual_issues:
                        issues.append(f"{person} 缺少当场含头全身正侧背三视图")
                input_ids.extend([*prop_ids, *frames])
                light = shot.get("lighting_preview")
                if light:
                    shot_figure(light, "lighting")
                    input_ids.append(light)
                else:
                    issues.append("缺少本镜照明预览")
                if "opening_lighting" in shot and (not light or shot["opening_lighting"] != light
                        or assets.get(light, {}).get("sha256") != assets.get(shot["board"], {}).get("sha256")):
                    issues.append(f"{number} 指定的照明首帧与本镜起始图不符")
                if "video_capability" in shot:
                    binding = shot["video_capability"]
                    try:
                        route, model = label(binding, "route"), label(binding, "model")
                        path = attachment(binding)
                        capability = json.loads(media[path.as_posix()])
                        if not isinstance(capability, dict) or (capability.get("route"), capability.get("model")) != (route, model):
                            raise ValueError("渠道或模型与能力记录不符")
                        limits = capability.get("reference_limits")
                        if not isinstance(limits, dict) or not {"images", "total"}.intersection(limits):
                            raise ValueError("能力记录缺少图像或总参考数量上限")
                        count = len(set(input_ids).union(boards))
                        rows.append(f"拟投送渠道　{route} / {model} · [能力记录]({quote(path.as_posix())}) · {binding['sha256']}")
                        for field, name in (("images", "图像"), ("total", "总参考")):
                            if field in limits:
                                limit = limits[field]
                                if type(limit) is not int or limit < 0:
                                    raise ValueError(f"{name}数量上限无效")
                                if count > limit:
                                    issues.append(f"{number} {route}/{model} 已列图像 {count} 份，{name}上限 {limit}")
                    except (KeyError, TypeError, ValueError, OSError) as error:
                        issues.append(f"{number} 渠道能力 · {error}")
                if issues:
                    blocked_shots[number] = issues
                    rows.append("本镜待补 · " + "、".join(issues))

                if not issues:
                    metadata = ("sha256", "role", "character_id", "look_id", "angle", "camera_id", "space_sha256")
                    shot_input = {
                        "scene": scene["id"], "camera": shot["camera_id"], "space_sha256": space["sha256"],
                        "direction": {**{field: label(shot, field) for field in ("purpose", "camera", "performance", "edit")},
                                      "dramatic_change": label(scene, "dramatic_change"),
                                      "lighting": light_notes,
                                      "events": [{"id": key, "description": label(events, key)} for key in shot["events"]]},
                        "actors": actors, "camera_frames": frames, "props": prop_ids,
                        "prop_continuity": prop_states,
                        "offscreen_cast": list(offscreen), "lighting_preview": light,
                        "narrative_cast": narrative_here, "sound": sound,
                        "references": {**{key: {k: assets[key][k] for k in metadata if k in assets[key]}
                                              for key in input_ids}, **boards}}
                    if "video_capability" in shot:
                        shot_input["video_capability"] = dict(shot["video_capability"])
                    if "opening_lighting" in shot:
                        shot_input["opening_lighting"] = light
                    if readings:
                        shot_input["reading_reviews"] = readings
                    shot_inputs[number] = shot_input
                rows.append("本镜实物　" + ("、".join(assets.get(key, {}).get("label", key) for key in prop_ids) or "无"))
            for event in shot["events"]:
                rows.append(f"{event}　{events[event]}")
        if bind_references and participants != cast:
            raise ValueError(f"{scene['id']}: cast missing from shot coverage: {sorted(cast - participants)}")
        if covered != set(events):
            raise ValueError(f"{scene['id']}: script events missing from coverage: {sorted(set(events) - covered)}")
    rows += [f"## {len(scenes)+2}. 审核记录", "当前为方案提案，待按材料、用途及维度记录实际审核意见。"]
    markdown = "\n\n".join(rows) + "\n"
    if bind_references:
        index_path = "shot-references.json"
        if index_path in media:
            raise ValueError("attachment conflicts with shot reference index")
        media[index_path] = json.dumps({"version": 3, "book_sha256": hashlib.sha256(markdown.encode()).hexdigest(),
                                        "shots": shot_inputs, "blocked_shots": blocked_shots}, ensure_ascii=False, indent=2).encode()
    return markdown, media


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("bundle", type=Path, help="new offline ZIP")
    parser.add_argument("--check-readings", action="store_true", help="require an explicit scene readability assessment")
    args = parser.parse_args()
    try:
        text, images = scene_book(json.loads(args.plan.read_text(encoding="utf-8")), args.plan.parent, check_readings=args.check_readings)
        with tempfile.NamedTemporaryFile(dir=args.bundle.parent) as draft:
            with zipfile.ZipFile(draft, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("project.review.md", text.encode())
                for name, data in images.items():
                    archive.writestr(name, data)
            draft.flush()
            os.fsync(draft.fileno())
            os.link(draft.name, args.bundle)
    except (ValueError, KeyError, OSError, TypeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
