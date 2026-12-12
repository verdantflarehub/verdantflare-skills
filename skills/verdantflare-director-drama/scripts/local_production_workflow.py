"""Build an editable, roster-specific short-drama workflow before a local shoot."""

CREW = "verdantflare-crew-"
DIRECTOR = "verdantflare-director-drama"
EPISODE = "verdantflare-director-episode"


def draft_workflow(team, scenes, materials):
    if not scenes or any(not episode or not entries or len(entries) != len(set(entries))
                         or any(not scene for scene in entries) for episode, entries in scenes.items()):
        raise ValueError("Give each episode a distinct list of named scenes")
    steps = []
    deliveries = {}
    field_director = EPISODE if EPISODE in team else DIRECTOR

    def add(key, role, outcome, needs, episode="", scene=""):
        steps.append(dict(key=key, role=role, outcome=outcome, needs=list(dict.fromkeys(needs)),
                          episode=episode, scene=scene))
        return key

    def crew(name, fallback):
        role = CREW + name
        return role if role in team else fallback

    story = add("series.script", crew("story", DIRECTOR), "分集分场、原对白、人物小传及物料条目", [])
    base = [story]
    if CREW + "style" in team:
        base.append(add("series.look", CREW + "style", "全片选用的画面样张、风格描述及允许变化", [story]))
    assets = {}
    kinds = {"character": "角色身份多视图与识别点", "costume": "妆造及衣层",
             "set": "固定空间白模与场景图", "props": "道具外观、持用状态"}
    available = {f"{episode}/{scene}" for episode, entries in scenes.items() for scene in entries}
    for name, material in materials.items():
        kind, uses = material.kind, material.uses
        if kind not in kinds or not name.strip() or not uses or set(uses) - available:
            raise ValueError("Each material needs its kind and actual episode/scene uses: " + name)
        fallback = crew("character", field_director) if kind == "costume" else field_director
        key = add("asset." + name, crew(kind, fallback), kinds[kind] + "：" + name, base)
        for where in uses:
            assets.setdefault(where, []).append(key)

    for episode, entries in scenes.items():
        selected = []
        for scene in entries:
            where = episode + "/" + scene
            prefix = where + "."
            refs = assets.get(where, [])
            board = add(prefix + "board", crew("storyboard", field_director),
                        "关键事件、反应与过渡、原对白及六项分镜表", [story], episode, scene)
            setup = [board, *refs, *base[1:]]
            for name, outcome in [("camera", "机位、焦距、视线、构图"),
                                  ("lighting", "空间主光、受光变化与材质"),
                                  ("movement", "运动触发、起中落幅与可切点")]:
                if CREW + name in team:
                    prior = setup if name == "movement" else [board, *refs]
                    setup.append(add(prefix + name, CREW + name, outcome, prior, episode, scene))
            if CREW + "storyboard" in team:
                setup.append(add(prefix + "frames", CREW + "storyboard",
                                 "按本场渠道决定并固定首帧、变化帧或尾帧及用途", setup, episode, scene))
            shot = crew("shot", field_director)
            plan = add(prefix + "shooting", shot, "本场基础拍摄单：覆盖、参考、模式和预算", setup, episode, scene)
            if CREW + "acting" in team:
                plan = add(prefix + "performance", CREW + "acting", "沿同版拍摄单细化动作、对白触发与反应",
                           [plan], episode, scene)
            take = add(prefix + "takes", shot, "实投参考、Take 媒体、镜号与源区间", [plan, *setup], episode, scene)
            scene_inputs = [take]
            if CREW + "continuity" in team:
                scene_inputs.append(add(prefix + "continuity", CREW + "continuity",
                                        "场记、接戏状态、逐条可用与退修区间", [board, take], episode, scene))
            dialogue = board
            if CREW + "dialogue" in team:
                dialogue = add(prefix + "dialogue", CREW + "dialogue", "台词发音、语气、原声及同步点",
                               [story, board], episode, scene)
                scene_inputs.append(dialogue)
            if CREW + "sound" in team:
                scene_inputs.append(add(prefix + "sound", CREW + "sound", "选用对白、环境、拟音或配乐及同步点",
                                        [dialogue, take], episode, scene))
            selected.append(add(prefix + "assembly", field_director, "逐镜 Take 选择、源入出点与接戏状态",
                                scene_inputs, episode, scene))
        deliveries[episode] = add(episode + ".cut", crew("editing", field_director),
                                  "可播放分集成片、有序选用时间线、声轨及下集入口", selected, episode)
    return dict(steps=steps, deliveries=deliveries)
