#!/usr/bin/env python3
"""Render the complete proposed scene book with verified, portable image references."""
import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import quote
import zipfile


def label(value, key):
    text = value[key]
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"missing {key}")
    return text


def scene_book(plan, root):
    bind_references = plan.get("bind_references", False)
    if type(bind_references) is not bool:
        raise ValueError("bind_references must be boolean")
    media = {}
    assets = plan["assets"]
    root = root.resolve()

    def attachment(asset):
        path = Path(label(asset, "path"))
        real = (root / path).resolve()
        if path.is_absolute() or ".." in path.parts or not real.is_relative_to(root):
            raise ValueError("expected in-project relative path")
        data = real.read_bytes()
        if hashlib.sha256(data).hexdigest() != asset["sha256"]:
            raise ValueError(f"{path}: changed reference bytes")
        media[path.as_posix()] = data
        return path

    def figure(asset_id, role, **bindings):
        asset = assets[asset_id]
        if asset["role"] != role:
            raise ValueError(f"{asset_id}: expected {role}")
        for key, expected in bindings.items():
            if asset.get(key) != expected:
                raise ValueError(f"{asset_id}: {key} differs from expected {expected}")
        path = attachment(asset)
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
            raise ValueError(f"{asset_id}: inline image required")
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
    for i, scene in enumerate(scenes, 2):
        rows += [f"## {i}. {scene['id']}　{label(scene, 'title')}", label(scene, "dramatic_change"),
                 "进场　" + label(scene, "entry"), "离场　" + label(scene, "exit"),
                 "光线与材质　" + label(scene, "lighting"), "声音　" + label(scene, "sound")]
        cast = set()
        voice_only = set()
        actor_inputs = {}
        for actor in scene["cast"]:
            identity = label(actor, "id")
            if identity in cast:
                raise ValueError(f"duplicate cast member {identity}")
            cast.add(identity)
            actor_binding = {"character_id": identity} if bind_references else {}
            rows.append(f"**{identity}**　{label(actor, 'presence')} · {label(actor, 'continuity')}")
            if actor.get("voice_only", False) is True:
                voice_only.add(identity)
                rows.append("仅声音出场，脸与本场造型不适用。")
                continue
            rows += [figure(actor["face"], "identity", **actor_binding),
                     figure(actor["look"], "wardrobe", **actor_binding)]
            if bind_references:
                actor_inputs[identity] = {"face": actor["face"], "look": actor["look"]}
            if bind_references and "body_views" in actor:
                views = actor["body_views"]
                if not isinstance(views, dict) or set(views) != {"front", "side", "back"}:
                    raise ValueError(f"{identity}: front, side and back views required")
                for angle in ("front", "side", "back"):
                    rows.append(figure(views[angle], "body_view", character_id=identity,
                                       look_id=actor["look"], angle=angle))
                if len({assets[key]["sha256"] for key in views.values()}) != 3:
                    raise ValueError(f"{identity}: repeated body view bytes")
                actor_inputs[identity]["views"] = views
                if actor.get("pack_views") is True:
                    from PIL import Image
                    panels = []
                    for angle in ("front", "side", "back"):
                        with Image.open(BytesIO(media[assets[views[angle]]["path"]])) as panel:
                            panels.append(panel.convert("RGB"))
                    board = Image.new("RGB", (sum(p.width for p in panels), max(p.height for p in panels)), "white")
                    offset = 0
                    for panel in panels:
                        board.paste(panel, (offset, 0))
                        offset += panel.width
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
        for prop in scene["props"]:
            rows += [label(prop, "continuity"), figure(prop["asset"], "prop")]
        space = scene["space_source"]
        space_binding = {"space_sha256": space["sha256"]} if bind_references else {}
        rows += [figure(scene["floorplan"], "space"), figure(scene["camera_plot"], "cameras", **space_binding)]
        rows += [figure(scene["elevation"], "elevation", **space_binding), figure(scene["light_plot"], "lighting")]
        model = attachment(space)
        rows.append(f"[固定空间参考]({quote(model.as_posix())})　{label(space, 'purpose')}")
        if not scene["shots"]:
            raise ValueError(f"{scene['id']}: no shot coverage")
        covered = set()
        participants = set()
        events = scene["events"]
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
            rows += [f"**{number}**　{label(shot, 'purpose')}", figure(shot["board"], "frame"),
                     "画内　" + ("、".join(onscreen) or "无人"), "画外参与　" + ("、".join(offscreen) or "无"),
                     "镜位／景别／运动　" + label(shot, "camera"),
                     "表演、对白与反应　" + label(shot, "performance"),
                     "听点与剪点　" + label(shot, "edit")]
            if bind_references or "camera_frame" in shot:
                rows.append(figure(shot["camera_frame"], "camera_frame",
                                   camera_id=label(shot, "camera_id"), space_sha256=space["sha256"]))
            if bind_references:
                prop_ids = shot["props"]
                scene_props = {prop["asset"] for prop in scene["props"]}
                if not isinstance(prop_ids, list) or not set(prop_ids) <= scene_props:
                    raise ValueError(f"{number}: prop outside this scene")
                actors = {name: actor_inputs[name] for name in onscreen}
                input_ids = []
                boards = {}
                for name, actor in actors.items():
                    input_ids.extend([actor["face"], actor["look"]])
                    if "board" in actor:
                        key = actor["board"]
                        boards[key] = {"role": "body_board", "character_id": name,
                                       "look_id": actor["look"], "sha256": key.removeprefix("body-board-"),
                                       "source_views": {a: assets[k]["sha256"] for a,k in actor["views"].items()}}
                    else:
                        input_ids.extend(actor.get("views", {}).values())
                frames = [shot["camera_frame"], *shot.get("camera_keyframes", [])]
                for key in frames[1:]:
                    rows.append(figure(key, "camera_frame", camera_id=shot["camera_id"], **space_binding))
                input_ids.extend([*prop_ids, *frames])
                metadata = ("sha256", "role", "character_id", "look_id", "angle", "camera_id", "space_sha256")
                shot_inputs[number] = {
                    "scene": scene["id"], "camera": shot["camera_id"], "space_sha256": space["sha256"],
                    "actors": actors, "camera_frames": frames, "props": prop_ids,
                    "references": {**{key: {k: assets[key][k] for k in metadata if k in assets[key]}
                                          for key in input_ids}, **boards}}
                for name, actor in actors.items():
                    if "views" not in actor:
                        rows.append(f"{name} 缺少全身三视图。本镜仅供方案审核，生成前补齐。")
                rows.append("本镜实物　" + ("、".join(assets[key]["label"] for key in prop_ids) or "无"))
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
        media[index_path] = json.dumps({"version": 2, "book_sha256": hashlib.sha256(markdown.encode()).hexdigest(),
                                        "shots": shot_inputs}, ensure_ascii=False, indent=2).encode()
    return markdown, media


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("bundle", type=Path, help="new offline ZIP")
    args = parser.parse_args()
    try:
        text, images = scene_book(json.loads(args.plan.read_text(encoding="utf-8")), args.plan.parent)
        with zipfile.ZipFile(args.bundle, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("project.review.md", text.encode())
            for name, data in images.items():
                archive.writestr(name, data)
    except (ValueError, KeyError, OSError, TypeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
