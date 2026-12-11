"""Build release-bound engineering guide previews; never install or publish."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys

import delivery as d

VERSION = '0.1.0'
SOURCES = {
    'docs/guides/desktop-agent-integration.md': 'Install.md',
    'docs/guides/details/desktop-agent-integration.skills.md': 'USER-SKILLS.md',
}
FILES = {'Install.md', 'USER-SKILLS.md', 'guide-manifest.json', 'SHA256SUMS'}
SCHEMA = 'vf.skills.guide-preview/v1'


def pinned_candidate(candidate, expected):
    d.need(isinstance(expected, str) and re.fullmatch(r'[0-9a-f]{64}', expected), 'INVALID_MANIFEST_PIN')
    raw = d.read_file(candidate, 'release-manifest.json', d.MAX_JSON)
    d.need(d.digest(raw) == expected, 'CANDIDATE_PIN_MISMATCH')
    result = d.verify(candidate)
    d.need(result['manifest_sha256'] == expected, 'CANDIDATE_CHANGED')
    return d.decode(raw)


def package_bindings(manifest):
    packages = {p['id']: p for p in manifest['packages']}
    result = {}
    for skill, entry in sorted(packages.items()):
        pending, closure = list(entry['requires']), set()
        while pending:
            dependency = pending.pop()
            d.need(dependency in packages and dependency != skill, 'GUIDE_DEPENDENCY_INVALID')
            if dependency not in closure:
                closure.add(dependency)
                pending.extend(packages[dependency]['requires'])
        result[skill] = {
            'version': entry['version'], 'artifact': entry['artifact'],
            'requires': entry['requires'], 'dependency_closure': sorted(closure),
        }
    return result


def binding(manifest, expected):
    return {
        'release_id': manifest['release_id'], 'candidate_manifest_sha256': expected,
        'candidate_source_lock_sha256': manifest['source_lock_sha256'],
        'authentication': manifest['authentication'], 'installable': manifest['installable'],
        'public_distribution': manifest['public_distribution'],
        'support_matrix': manifest['support_matrix'], 'packages': package_bindings(manifest),
    }


def checksums(files):
    return ''.join(f'{d.digest(data)}  {name}\n' for name, data in sorted(files.items())).encode()


def build(workspace, candidate, expected, output):
    manifest = pinned_candidate(candidate, expected)
    state = d.source_state(workspace)
    sources = {name: d.read_file(workspace, name) for name in SOURCES}
    text = sources[next(iter(SOURCES))].decode('utf-8')
    prompts = re.findall(r'^> 请从 VF Center .+固定发行 \{\{release_id\}\} 的 ([a-z0-9-]+)，', text, re.M)
    skills = re.findall(r'^- `([a-z0-9-]+)`：', sources[list(SOURCES)[1]].decode('utf-8'), re.M)
    d.need(len(prompts) == len(skills) == len(d.IDS) and set(prompts) == set(skills) == set(d.IDS),
           'GUIDE_SKILL_SET_MISMATCH')
    prefix = (
        '> 工程预览：未签名（unsigned），installable=false，public_distribution=false；'
        '十个桌面／系统环境均 not_run，不可用于正式安装。\n> '
        f'固定候选：`{manifest["release_id"]}`；manifest SHA-256：`{expected}`。\n> '
        '由主仓库 docs/guides/ 生成，请勿手工修改；来源和依赖见同版指南包的 guide-manifest.json。\n\n'
    )
    files = {}
    for source, name in SOURCES.items():
        body = sources[source].decode('utf-8').replace('{{release_id}}', manifest['release_id'])
        body = body.replace('(details/desktop-agent-integration.skills.md)', '(USER-SKILLS.md)')
        body = body.replace('(../desktop-agent-integration.md)', '(Install.md)')
        if name == 'Install.md':
            body = body.replace(
                '本文件是发行指南主稿。`' + manifest['release_id'] + '` 由发行构建替换；主稿中的提示词尚不可直接作为安装指令。',
                '本文件是固定候选的指南预览，提示词仅供核对；当前候选不可安装。')
        d.need('{{' not in body and '}}' not in body, 'GUIDE_TEMPLATE_UNRESOLVED')
        title, separator, remainder = body.partition('\n\n')
        d.need(bool(separator), 'GUIDE_TITLE_MISSING')
        files[name] = (title + '\n\n' + prefix + remainder).encode('utf-8')
    record = {
        'schema_version': SCHEMA, 'builder_version': VERSION, 'stage': 'engineering-preview',
        **binding(manifest, expected), 'guide_source_repository': state,
        'guide_sources': {name: d.record_bytes(data) for name, data in sorted(sources.items())},
        'builder_sha256': d.digest(Path(__file__).read_bytes()),
        'files': {name: d.record_bytes(data) for name, data in sorted(files.items())},
    }
    files['guide-manifest.json'] = d.encoded(record)
    files['SHA256SUMS'] = checksums(files)
    d.need(all(d.read_file(workspace, name) == data for name, data in sources.items())
           and d.source_state(workspace) == state, 'GUIDE_SOURCE_CHANGED')
    d.need(pinned_candidate(candidate, expected) == manifest, 'CANDIDATE_CHANGED')
    output = Path(output).absolute()
    d.need(not output.exists() and not output.is_symlink(), 'GUIDE_OUTPUT_EXISTS')
    d.need(all(not p.is_symlink() for p in output.parents), 'OUTPUT_SYMLINK')
    output.mkdir()
    try:
        for name, data in files.items():
            with (output / name).open('xb') as stream:
                stream.write(data)
        return verify(candidate, expected, output, d.digest(files['guide-manifest.json']))
    except BaseException:
        shutil.rmtree(output)
        raise


def verify(candidate, expected, guide, guide_expected):
    manifest = pinned_candidate(candidate, expected)
    d.need(isinstance(guide_expected, str) and re.fullmatch(r'[0-9a-f]{64}', guide_expected), 'INVALID_GUIDE_PIN')
    raw = d.read_file(guide, 'guide-manifest.json', d.MAX_JSON)
    d.need(d.digest(raw) == guide_expected, 'GUIDE_PIN_MISMATCH')
    record = d.decode(raw)
    d.exact(record, ('schema_version', 'builder_version', 'stage', *binding(manifest, expected),
                     'guide_source_repository', 'guide_sources', 'builder_sha256', 'files'))
    d.need(record['schema_version'] == SCHEMA and record['builder_version'] == VERSION
           and record['stage'] == 'engineering-preview', 'UNSUPPORTED_GUIDE')
    d.need(all(record.get(k) == v for k, v in binding(manifest, expected).items()), 'GUIDE_RELEASE_MISMATCH')
    d.need(set(record['guide_sources']) == set(SOURCES)
           and set(record['files']) == {'Install.md', 'USER-SKILLS.md'}, 'GUIDE_FILE_SET_MISMATCH')
    for item in [*record['guide_sources'].values(), *record['files'].values()]:
        d.validate_byte_record(item)
    d.exact(record['guide_source_repository'], ('commit', 'dirty'))
    state = record['guide_source_repository']
    d.need(isinstance(state['commit'], str) and re.fullmatch(r'[0-9a-f]{40,64}', state['commit'])
           and type(state['dirty']) is bool, 'GUIDE_SOURCE_STATE_INVALID')
    d.need(isinstance(record['builder_sha256'], str)
           and re.fullmatch(r'[0-9a-f]{64}', record['builder_sha256']), 'GUIDE_BUILDER_HASH_INVALID')
    files = {'guide-manifest.json': raw}
    for name, item in record['files'].items():
        files[name] = d.read_file(guide, name)
        d.need(d.record_bytes(files[name]) == item, 'GUIDE_FILE_HASH_MISMATCH')
    d.need(d.read_file(guide, 'SHA256SUMS', d.MAX_JSON) == checksums(files), 'GUIDE_CHECKSUM_MISMATCH')
    entries = list(Path(guide).iterdir())
    d.need({p.name for p in entries} == FILES and all(p.is_file() and not p.is_symlink() for p in entries),
           'GUIDE_UNEXPECTED_FILE')
    return {'status': 'guide_integrity_verified', 'release_id': manifest['release_id'],
            'guide_manifest_sha256': guide_expected, 'candidate_manifest_sha256': expected,
            'prompts': len(d.IDS), 'authentication': 'unsigned', 'installable': False,
            'public_distribution': False, 'desktop_acceptance': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('build', 'verify'):
        p = sub.add_parser(command)
        p.add_argument('--candidate', type=Path, required=True)
        p.add_argument('--manifest-sha256', required=True)
        if command == 'build':
            p.add_argument('--workspace', type=Path, required=True)
            p.add_argument('--output', type=Path, required=True)
        else:
            p.add_argument('--guide', type=Path, required=True)
            p.add_argument('--guide-sha256', required=True)
    args = parser.parse_args()
    try:
        if args.command == 'build':
            result = build(args.workspace, args.candidate, args.manifest_sha256, args.output)
        else:
            result = verify(args.candidate, args.manifest_sha256, args.guide, args.guide_sha256)
        print(d.encoded(result).decode('utf-8'), end='')
        return 0
    except (d.Invalid, OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        code = str(error) if isinstance(error, d.Invalid) else type(error).__name__
        print(d.encoded({'status': 'rejected', 'code': code}).decode('utf-8'), end='')
        return 2


if __name__ == '__main__':
    sys.exit(main())
