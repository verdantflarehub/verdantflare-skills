"""Explicit, source-locked public document and MCP client projections."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import posixpath
import re
from urllib.parse import unquote

RESOURCES = {
    'scripts/artifact_transfer.py': 'skills/verdantflare-atomic-artifact/scripts/artifact_transfer.py',
    'references/common-artifact-reuse.md': 'skills/_shared/artifact-reuse.md',
    'scripts/artifact_reuse.py': 'skills/_shared/artifact_reuse.py',
    'references/common-cross-shot-identity.md': 'skills/_shared/cross-shot-identity.md',
    'references/common-connection.md': 'src/desktop-skill-delivery/public-docs/common-connection.md',
    'references/common-project-world.md': 'src/desktop-skill-delivery/public-docs/common-project-world.md',
    'references/common-workspace.md': 'src/hub-skill-release/guides/workspace.md',
    'references/common-crew-learning.md': 'skills/_shared/crew-learning.md',
    'references/common-crew-task.md': 'skills/_shared/crew-task.md',
    'references/common-crew-transfer.md': 'skills/_shared/crew-transfer.md',
}
REBASE = {
    'skills/_shared/artifact-reuse.md': 'references/common-artifact-reuse.md',
    'skills/_shared/cross-shot-identity.md': 'references/common-cross-shot-identity.md',
    'skills/ENVIRONMENT.md': 'references/common-connection.md',
    'skills/_shared/project-world.md': 'references/common-project-world.md',
    'skills/_shared/project-world-client.md': 'references/common-workspace.md',
    'skills/_shared/crew-learning.md': 'references/common-crew-learning.md',
    'skills/_shared/crew-task.md': 'references/common-crew-task.md',
    'skills/_shared/crew-transfer.md': 'references/common-crew-transfer.md',
    'src/desktop-skill-delivery/public-docs/common-connection.md': 'references/common-connection.md',
    'src/desktop-skill-delivery/public-docs/common-project-world.md': 'references/common-project-world.md',
}
VIDEO_PROJECTOR = 'src/desktop-skill-delivery/video_projection.py'
LINK = re.compile(r'(\]\()(<[^>\n]+>|[^\s)]+)(\))')


SOURCE_NAMES = json.loads(Path(__file__).with_name('source_names.json').read_text(encoding='utf-8'))
PROJECTED_RECIPES = frozenset({
    'src/hub-skill-release/recipes/public.json',
    'src/hub-skill-release/recipes/artifact.json',
})


def source_id(sid):
    return SOURCE_NAMES.get(sid, sid)


def release_names(name, raw):
    # Keep package metadata and cross-skill references on stable installation IDs.
    if name.endswith(('.md', '.yaml', '.json', '.py', '.ps1')):
        for old, new in SOURCE_NAMES.items():
            raw = raw.replace(new.encode(), old.encode())
    return raw


def source_path(sid, name):
    return RESOURCES.get(name, 'skills/' + source_id(sid) + '/' + name)


def document(sid, name, raw, *, source_commit=None):
    text = raw.decode('utf-8')
    original = source_path(sid, name)

    def link(match):
        target, separator, anchor = match[2].strip('<>').partition('#')
        decoded = unquote(target)
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(original), decoded))
        if decoded.startswith('https://github.com/verdantflarehub/verdantflare-skills/blob/'):
            resolved = decoded.split('/skills/', 1)[-1]
            resolved = 'skills/' + resolved
        # These optional crew roles are documented in the same source revision.
        if (sid == 'verdantflare-director-mv' and name == 'resources/templates/01.Workflow.md'
                and resolved in {f'skills/verdantflare-{role}/SKILL.md' for role in (
                    'crew-set', 'crew-storyboard', 'crew-editing', 'director-stage', 'director-sequence')}):
            if not re.fullmatch(r'[0-9a-f]{40}', source_commit or ''):
                raise ValueError('workflow role reference requires a source commit')
            url = f'https://github.com/verdantflarehub/verdantflare-skills/blob/{source_commit}/{resolved}'
            return match[1] + url + (separator + anchor if separator else '') + match[3]
        # The shot specialist is not bundled with the short-drama package.
        shot_gate = (source_id(sid) == 'verdantflare-director-shortdrama'
                     and name == 'references/production/execution-gate.md'
                     and resolved == 'skills/verdantflare-crew-shot/references/01.produce-shot.entrypoint.md')
        # Frame can deliver scouting alone. Pin optional production handoffs to this source.
        frame_handoff = sid == 'verdantflare-crew-frame' and resolved in {
            'skills/verdantflare-atomic-image/SKILL.md',
            'skills/verdantflare-atomic-image/references/02.i2i-edit.entrypoint.md',
            'skills/verdantflare-crew-character/references/00.common.workflow.md',
            'skills/verdantflare-crew-midjourney/SKILL.md',
            'skills/verdantflare-crew-midjourney/references/01.scout.entrypoint.md',
            'skills/verdantflare-crew-midjourney/references/02.features.entrypoint.md',
            'skills/verdantflare-crew-midjourney/references/03.face.entrypoint.md',
            'skills/verdantflare-crew-midjourney/references/04.wardrobe.entrypoint.md',
            'skills/verdantflare-crew-midjourney/references/05.distant.entrypoint.md',
            'skills/verdantflare-crew-midjourney/references/06.restore.entrypoint.md',
            'skills/verdantflare-crew-midjourney/references/07.relight.entrypoint.md',
            'skills/verdantflare-crew-set/SKILL.md',
            'skills/verdantflare-crew-shot/SKILL.md',
            'skills/verdantflare-crew-storyboard/SKILL.md',
            'skills/verdantflare-crew-storyboard/references/02.keyframe.entrypoint.md',
            'skills/verdantflare-crew-style/SKILL.md',
            'skills/verdantflare-internal-mjstyle/references/03.compare.entrypoint.md',
            'skills/verdantflare-internal-mjstyle/references/06.shot.entrypoint.md',
        }
        character_handoff = sid == 'verdantflare-crew-character' and resolved in {
            'skills/verdantflare-crew-frame/SKILL.md',
            'skills/verdantflare-crew-frame/resources/frame.md',
        }
        if shot_gate or frame_handoff or character_handoff or resolved in {
            'skills/verdantflare-crew-character/SKILL.md',
            'skills/verdantflare-crew-style/references/production-look.md',
            'skills/_shared/visual-repair-consistency.md',
            'skills/_shared/director-project-workflow.md',
        }:
            if not re.fullmatch(r'[0-9a-f]{40}', source_commit or ''):
                raise ValueError('external source reference requires a source commit')
            url = f'https://github.com/verdantflarehub/verdantflare-skills/blob/{source_commit}/{resolved}'
            return match[1] + url + (separator + anchor if separator else '') + match[3]
        if resolved in REBASE:
            destination = posixpath.relpath(REBASE[resolved], posixpath.dirname(name))
            return match[1] + destination + (separator + anchor if separator else '') + match[3]
        return match[0]

    if name == 'references/common-crew-task.md':
        text = text.replace('[本地制作 MCP](../verdantflare-director-drama/references/local-production.md)', '本地制作 MCP')
    text = LINK.sub(link, text)
    if source_id(sid) == 'verdantflare-atomic-video':
        if name == 'SKILL.md':
            private = '，Higgsfield 管理员私有 CLI 为 [higgsfield.py](scripts/higgsfield.py)'
            if text.count(private) != 1:
                raise ValueError('public Video entrypoint changed; review projection')
            text = text.replace(private, '')
        elif name == 'references/higgsfield.md':
            start, end = '## 3. 管理员私有 CLI\n', '## 4. 验证边界\n'
            if text.count(start) != 1 or text.count(end) != 1:
                raise ValueError('public Higgsfield reference changed; review projection')
            text = text[:text.index(start)] + (
                '## 3. 渠道维护\n\n供应商登录、凭据刷新与渠道配置由 VF 后台维护。'
                '用户只配置 Studio MCP，不安装或运行供应商私有 CLI。\n\n'
            ) + text[text.index(end):]
            text = text.replace('官方 CLI 固定为 1.1.26，运行时归本 Skill 的 `.runtime/` 私有目录，不要求全局安装。',
                                '供应商运行时由 VF 后台维护，技能包不包含该运行时。')
            text = text.replace('私有运行时、Studio 异步任务和中央 Artifact 固定 ContentRef',
                                '服务端受管运行时、Studio 异步任务和中央 Artifact 固定 ContentRef')
        elif name == 'references/channels.md':
            text = re.sub(r'；管理员 OAuth 与服务器 PVC 交接通过私有运行时.*?执行，',
                          '；供应商授权与配置由 VF 后台维护，', text)
            text = re.sub(r'3\. \*\*配置校验与预检\*\*：.*?提交前调用',
                          '3. **配置校验与预检**：用户沿用 Studio MCP 连接，渠道配置由后台维护。提交前调用', text)
            text = text.replace('会员渠道与私有 CLI', '受管会员渠道')
            text = re.sub(r'；管理员执行 Higgsfield 私有 CLI.*?。', '。', text)
        elif name == 'references/04.ref2v.entrypoint.md':
            text = '\n'.join(line for line in text.split('\n')
                             if not any(term in line for term in ('scripts/higgsfield.py', 'scripts/config.py', 'scripts/check-config.py')))
    return text.encode('utf-8')


def video_client(root, raw):
    spec = importlib.util.spec_from_file_location('public_video_mcp_projection', root / VIDEO_PROJECTOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.project(raw, hashlib.sha256(raw).hexdigest())[0]


def verify_links(payloads):
    """Every relative Markdown document reference must resolve inside the snapshot."""
    missing = []
    for path, raw in payloads.items():
        if not path.endswith('.md'):
            continue
        text = re.sub(r'(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$', '', raw.decode('utf-8'))
        text = re.sub(r'(`+)[^`]*?\1', '', text)
        for _, target, _ in LINK.findall(text):
            target = unquote(target.strip('<>').split('#', 1)[0])
            if not target or re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', target):
                continue
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
            if resolved not in payloads:
                missing.append(path + ' -> ' + resolved)
    if missing:
        raise ValueError('missing published reference:\n' + '\n'.join(missing))
