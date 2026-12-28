"""Trusted single-skill v4 inputs; no installation and no Hub writes."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import zipfile

import build as common
import public_projection

SCHEMA = 'vf.skills.handoff/v4'
REPOSITORY = 'verdantflarehub/verdantflare-skills'
SEMVER = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-([0-9A-Za-z-]+\.)*[0-9A-Za-z-]+)?(\+([0-9A-Za-z-]+\.)*[0-9A-Za-z-]+)?')


def valid_version(value):
    if not isinstance(value, str) or len(value) > 128 or not SEMVER.fullmatch(value):
        return False
    plain = value.split('+', 1)[0]
    if '-' in plain:
        return all(not (part.isascii() and part.isdigit() and len(part) > 1 and part[0] == '0')
                   for part in plain.split('-', 1)[1].split('.'))
    return True


def release_id(skill_id, version):
    common.require(isinstance(skill_id, str) and common.ID.fullmatch(skill_id)
                   and valid_version(version), 'invalid independent skill identity')
    return common.sha((skill_id + '\0' + version).encode())


def strict_json(data):
    def pairs(items):
        result = {}
        for key, value in items:
            common.require(key not in result, 'duplicate JSON key')
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('invalid JSON constant')))


def dependency_locks(items, required, owner):
    common.require(isinstance(items, list) and len(items) <= 32, 'invalid dependency lock list')
    common.require(isinstance(required, list) and all(isinstance(x, str) and common.ID.fullmatch(x) for x in required),
                   'invalid dependency declarations')
    result, seen = [], set()
    for item in items:
        common.require(isinstance(item, dict) and set(item) in (
            {'skill_id', 'package_version', 'sha256'}, {'skill_id', 'legacy_release_id', 'sha256'}),
            'dependency must specify exactly one fixed version kind')
        sid = item['skill_id']
        common.require(isinstance(sid, str) and common.ID.fullmatch(sid) and sid != owner and sid not in seen,
                       'invalid or duplicate dependency identity')
        common.require(isinstance(item['sha256'], str) and re.fullmatch(r'[0-9a-f]{64}', item['sha256']), 'invalid dependency digest')
        if 'package_version' in item:
            common.require(valid_version(item['package_version']), 'invalid dependency SemVer')
        else:
            old = item['legacy_release_id']
            common.require(isinstance(old, str) and common.RELEASE.fullmatch(old) and '..' not in old,
                           'invalid legacy dependency batch')
        seen.add(sid)
        result.append(dict(item))
    common.require(seen == set(required) and len(required) == len(set(required)), 'dependency declarations and locks differ')
    return sorted(result, key=lambda item: item['skill_id'])


def read_zip(raw):
    common.require(len(raw) <= common.MAX_ARCHIVE, 'dependency archive too large')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        items = archive.infolist()
        common.require(len(items) <= common.MAX_ENTRIES and len({f.filename for f in items}) == len(items)
                       and sum(f.file_size for f in items) <= common.MAX_EXPANDED, 'invalid dependency archive bounds')
        result = {}
        for item in items:
            common.safe_path(item.filename)
            mode = item.external_attr >> 16
            common.require(not item.is_dir() and stat.S_IFMT(mode) in (0, stat.S_IFREG)
                           and item.file_size <= 16 * 1024 * 1024, 'unsafe dependency file')
            result[item.filename] = archive.read(item)
        return result


def fixed_dependency_payloads(locks, directory, fetch=False, *, install_order=None):
    """Resolve only trusted fixed releases. Never read dependency working trees."""
    payloads, by_id, active, archives = {}, {}, set(), {}
    size = 0
    archive_size = 0

    def archive_for(source):
        nonlocal archive_size
        if source not in archives:
            common.require(directory is not None, 'fixed dependency archive directory required')
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / ('vf-hub-skill-input-' + source + '.zip')
            common.require(not any(parent.is_symlink() for parent in [path, *path.absolute().parents]),
                           'dependency archive symlink rejected')
            if not path.exists() and fetch:
                common.require(os.environ.get('GITHUB_ACTIONS') == 'true'
                               and os.environ.get('GITHUB_REPOSITORY') == REPOSITORY
                               and os.environ.get('GITHUB_REF') == 'refs/heads/release',
                               'dependency fetch is restricted to the trusted release workflow')
                subprocess.run(['gh', 'release', 'download', 'vf-hub-skill-input-' + source,
                                '--repo', REPOSITORY, '--pattern', path.name, '--dir', str(directory)], check=True)
            common.require(path.is_file() and path.stat().st_size <= common.MAX_ARCHIVE, 'missing fixed dependency archive')
            entries = read_zip(path.read_bytes())
            archive_size += sum(len(data) for data in entries.values())
            common.require(archive_size <= common.MAX_EXPANDED, 'combined dependency archives exceed limit')
            manifest = strict_json(entries['candidate/release-manifest.json'])
            common.require(manifest['release_id'] == source and manifest['schema_version'] in
                           ('vf.skills.handoff/v2', 'vf.skills.handoff/v3', SCHEMA), 'dependency source identity mismatch')
            common.require(common.sha(entries['candidate/source-lock.json']) == manifest['source_lock_sha256'],
                           'dependency provenance mismatch')
            archives[source] = entries, manifest
        return archives[source]

    def visit(ref):
        nonlocal size
        sid = ref['skill_id']
        identity = (ref.get('package_version'), ref.get('legacy_release_id'), ref['sha256'])
        common.require(sid not in active, 'dependency cycle')
        if sid in by_id:
            common.require(by_id[sid] == identity, 'conflicting versions in dependency closure')
            return
        common.require(len(by_id) < 31, 'dependency closure including target exceeds 32 skills')
        by_id[sid] = identity
        active.add(sid)
        source = ref.get('legacy_release_id') or release_id(sid, ref['package_version'])
        entries, manifest = archive_for(source)
        is_v4 = manifest['schema_version'] == SCHEMA
        common.require(is_v4 == ('package_version' in ref), 'dependency version kind mismatch')
        packs = {item['id']: item for item in manifest['packages']}
        common.require(len(packs) == len(manifest['packages']) and sid in packs, 'missing or duplicate dependency package')
        pack = packs[sid]
        common.require(pack['version'] == (ref['package_version'] if is_v4 else source), 'dependency version mismatch')
        artifact = pack['artifact']
        common.require(artifact['path'] == f'packages/{sid}.zip'
                       and artifact['file_manifest'] == f'manifests/{sid}.json', 'dependency package path mismatch')
        package = entries['candidate/' + artifact['path']]
        file_manifest = entries['candidate/' + artifact['file_manifest']]
        common.require(common.sha(package) == ref['sha256'] == artifact['sha256'] and len(package) == artifact['size']
                       and common.sha(file_manifest) == artifact['file_manifest_sha256'], 'fixed dependency digest mismatch')
        files = read_zip(package)
        declared = strict_json(file_manifest)
        common.require(declared['skill_id'] == sid and len(declared['files']) == len(files)
                       and len({item['path'] for item in declared['files']}) == len(files), 'invalid dependency file manifest')
        common.require(sid + '/SKILL.md' in files and files[sid + '/SKILL.md'].strip(), 'dependency lacks SKILL.md')
        for item in declared['files']:
            name = item['path']
            common.require(name.startswith(sid + '/') and name in files
                           and common.record(files[name]) == {'size': item['size'], 'sha256': item['sha256']},
                           'dependency file proof mismatch')
        size += sum(len(data) for data in files.values())
        common.require(size <= common.MAX_EXPANDED and len(payloads) + len(files) <= common.MAX_ENTRIES,
                       'combined dependency content limit exceeded')
        payloads.update(files)
        if is_v4:
            nested = dependency_locks(pack['dependency_locks'], pack['requires'], sid)
        else:
            nested = []
            for child in pack['requires']:
                common.require(child in packs, 'legacy dependency absent from original batch')
                nested.append({'skill_id': child, 'legacy_release_id': source, 'sha256': packs[child]['artifact']['sha256']})
            nested = dependency_locks(nested, pack['requires'], sid)
        for dep in nested:
            visit(dep)
        active.remove(sid)
        if install_order is not None:
            install_order.append(ref)

    for item in locks:
        visit(item)
    return payloads


def build(root, recipe_name, skill_id, version, locks, *, allow_dirty=False, dependency_directory=None,
          fetch_dependencies=False):
    source_id = release_id(skill_id, version)
    common.require(not root.is_symlink(), 'source root symlink rejected')
    state = common.git_state(root)
    common.require(allow_dirty or not state['dirty'], 'source working tree is dirty')
    captured = {}

    def source(name):
        data = common.read_source(root, name)
        captured[name] = data
        return data

    public = recipe_name in public_projection.PROJECTED_RECIPES
    director = recipe_name == 'src/hub-skill-release/recipes/public.json' and skill_id == 'verdantflare-director-local'
    # The composite entry is v4 only. Never add its generated files to a v3 snapshot.
    recipe = strict_json(source('src/director-local/recipe.json' if director else recipe_name))
    common.require(isinstance(recipe, dict) and set(recipe) == {'skills'} and isinstance(recipe['skills'], list), 'invalid recipe')
    matches = [item for item in recipe['skills'] if item.get('id') == skill_id]
    common.require(len(matches) == 1, 'recipe must contain the target exactly once')
    item = matches[0]
    common.require(set(item) == {'id', 'requires', 'files'} and isinstance(item['files'], list)
                   and len(item['files']) == len(set(item['files'])) and 'SKILL.md' in item['files'], 'invalid target recipe')
    common.require(isinstance(item['requires'], list), 'invalid target dependencies')
    locked = dependency_locks(locks, item['requires'], skill_id)
    source('src/hub-skill-release/source_names.json')
    source(common.LINTER)
    payload = {}
    if director:
        import runpy
        common.require(root.resolve() == Path(__file__).resolve().parents[2], 'director source root mismatch')
        common.require(not locked and not item['requires'], 'director package must stand alone')
        common.lint_skills(root, [skill_id], template_root='src/director-local')
        builder = 'src/director-local/build.py'
        source(builder)
        source(public_projection.VIDEO_PROJECTOR)
        source('src/director-local/knowledge_coverage.py')
        director_builder = runpy.run_path(str(root / builder))
        projected = director_builder['assemble'](source)
        common.require(set(projected) == set(item['files']), 'director projection differs from recipe')
        metadata = strict_json(projected['manifest.json'])
        common.require(metadata['version'] == version and metadata['skills_baseline'] == state['commit'],
                       'director source version mismatch')
        common.require(allow_dirty or not metadata['local_skill_inputs'], 'uncommitted director sources')
    else:
        common.lint_skills(root, [skill_id])
    for name in item['files']:
        common.safe_path(name)
        common.require(not any(p.startswith('.') for p in name.split('/')), 'hidden source file rejected')
        if director:
            payload[skill_id + '/' + name] = projected[name]
            continue
        key = public_projection.source_path(skill_id, name) if public else 'skills/' + public_projection.source_id(skill_id) + '/' + name
        raw = public_projection.release_names(name, source(key)) if skill_id in public_projection.SOURCE_NAMES else source(key)
        if public and name.endswith('.md'):
            raw = public_projection.document(skill_id, name, raw, source_commit=state['commit'])
        elif public and public_projection.source_id(skill_id) == 'verdantflare-atomic-video' and name == 'scripts/video_client.py':
            source(public_projection.VIDEO_PROJECTOR)
            raw = public_projection.video_client(root, raw)
        payload[skill_id + '/' + name] = raw
    common.require(payload[skill_id + '/SKILL.md'].strip(), 'empty SKILL.md')
    install_order = []
    dependencies = fixed_dependency_payloads(locked, dependency_directory, fetch_dependencies,
                                             install_order=install_order)
    common.require(not any(name.startswith(skill_id + '/') for name in dependencies), 'target in dependency closure')
    public_projection.verify_links({**dependencies, **payload})
    def render_guide(name, digest):
        template = source('src/hub-skill-release/guides/v4/' + name).decode()
        substitutions = {'skill_id': skill_id, 'package_version': version, 'release_id': source_id,
                         'package_sha256': digest,
                         'dependencies': '\n'.join('- `' + dep['skill_id'] + '` · ' + dep.get('package_version', 'legacy:' + dep.get('legacy_release_id', '')) + ' · SHA-256 `' + dep['sha256'] + '`' for dep in install_order) or '无依赖。'}
        for key, value in substitutions.items():
            template = template.replace('{{' + key + '}}', value)
        common.require('{{' not in template, 'unresolved v4 guide placeholder')
        return template.encode()

    # The inner guide cannot contain its own ZIP digest. The external guide binds it.
    plan_path = skill_id + '/offline-plan.json'
    guide_path = skill_id + '/Install.md'
    common.require(not {plan_path, guide_path}.intersection(payload), 'reserved offline guide path')
    payload[plan_path] = common.encoded({
        'skill_id': skill_id, 'package_version': version, 'dependencies': install_order,
        'files': {path: common.record(data) for path, data in sorted(payload.items())}})
    payload[guide_path] = render_guide('Install.md', '见下载页或包外同版指南，解压后按 offline-plan.json 校验')
    package = common.zip_bytes(payload)
    if director:
        director_builder['check_coverage'](package)
    fm = common.encoded({'skill_id': skill_id, 'files': [{'path': path, **common.record(raw)} for path, raw in sorted(payload.items())]})
    guides = {name: render_guide(name, common.sha(package)) for name in ('Install.md', 'USER-SKILLS.md')}
    for name in ('src/hub-skill-release/build.py', 'src/hub-skill-release/version_build.py', 'src/hub-skill-release/public_projection.py'):
        source(name)
    common.require(0 < len(captured) <= common.MAX_ENTRIES, 'source file count limit exceeded')
    lock = common.encoded({'schema_version': SCHEMA, 'release_id': source_id, 'source_repository': state,
                           'files': {name: common.record(data) for name, data in sorted(captured.items())}})
    pack = {'id': skill_id, 'version': version, 'requires': item['requires'], 'dependency_locks': locked,
            'status': 'assembled', 'blockers': [], 'artifact': {'path': 'packages/' + skill_id + '.zip',
             **common.record(package), 'file_manifest': 'manifests/' + skill_id + '.json', 'file_manifest_sha256': common.sha(fm)}}
    manifest = common.encoded({'schema_version': SCHEMA, 'release_id': source_id, 'release_stage': 'integration-candidate',
                               'authentication': 'unsigned', 'installable': False, 'public_distribution': False,
                               'source_lock_sha256': common.sha(lock), 'packages': [pack]})
    files = {'candidate/release-manifest.json': manifest, 'candidate/source-lock.json': lock,
             'candidate/packages/' + skill_id + '.zip': package, 'candidate/manifests/' + skill_id + '.json': fm,
             **{'guides/' + name: raw for name, raw in guides.items()},
             'guides/guide-manifest.json': common.encoded({'release_id': source_id, 'candidate_manifest_sha256': common.sha(manifest),
                                                         'files': {name: common.record(raw) for name, raw in guides.items()}})}
    common.require(common.git_state(root) == state and all(common.read_source(root, name) == raw for name, raw in captured.items()),
                   'source changed during v4 build')
    return common.zip_bytes(files)
