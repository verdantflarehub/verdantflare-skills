"""Build selected, release-bound Hub skill inputs without installing or publishing."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import zipfile

import public_projection

SCHEMA = 'vf.skills.handoff/v3'
ID = re.compile(r'[a-z0-9][a-z0-9-]{1,62}')
RELEASE = re.compile(r'[a-z0-9][a-z0-9.-]{0,63}')
MAX_FILE = 4 * 1024 * 1024
MAX_ARCHIVE = 32 * 1024 * 1024
MAX_ENTRIES = 1024
MAX_EXPANDED = 64 * 1024 * 1024
# Repository skill-structure gate (verdantflare-meta-skill); its dependencies must be installed.
LINTER = 'skills/verdantflare-meta-skill/scripts/lint_skill.py'
LINT_TIMEOUT = 120


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def record(data):
    return {'size': len(data), 'sha256': sha(data)}


def safe_path(name):
    require(isinstance(name, str) and bool(name) and '\\' not in name,
            'invalid relative path')
    parts = name.split('/')
    require(all(re.fullmatch(r'[\w.& -]+', p) and p.strip() == p and p not in ('.', '..')
                for p in parts), 'unsafe relative path')
    return PurePosixPath(name)


def read_source(root, relative):
    parts = safe_path(relative).parts
    current = root
    for part in parts:
        current = current / part
        require(not current.is_symlink(), 'source symlink rejected')
    mode = current.stat()
    require(stat.S_ISREG(mode.st_mode) and mode.st_size <= MAX_FILE,
            'source type or size invalid')
    return current.read_bytes()


def zip_bytes(files):
    require(len(files) <= MAX_ENTRIES and sum(len(data) for data in files.values()) <= MAX_EXPANDED,
            'archive entry or expanded-size limit exceeded')
    require(all(len(data) <= 16 * 1024 * 1024 for data in files.values()), 'archive entry too large')
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            safe_path(name)
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            # Match the Linux release builder when deriving immutable dependency digests.
            info.create_system = 3
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, data)
    require(len(stream.getvalue()) <= MAX_ARCHIVE, 'archive exceeds 32 MiB')
    return stream.getvalue()


def validate_recipe(recipe):
    require(set(recipe) == {'skills'} and isinstance(recipe['skills'], list)
            and 1 <= len(recipe['skills']) <= 32, 'expected 1 to 32 skills')
    skills = {}
    for item in recipe['skills']:
        require(set(item) == {'id', 'requires', 'files'}, 'invalid skill fields')
        sid = item['id']
        require(isinstance(sid, str) and ID.fullmatch(sid) and sid not in skills,
                'invalid or duplicate skill id')
        require(isinstance(item['files'], list) and 'SKILL.md' in item['files']
                and len(item['files']) == len(set(item['files'])), 'invalid file selection')
        for name in item['files']:
            safe_path(name)
            require(not any(p.startswith('.') for p in name.split('/')),
                    'hidden files cannot be published')
        deps = item['requires']
        require(isinstance(deps, list) and all(isinstance(d, str) and ID.fullmatch(d) for d in deps)
                and len(deps) == len(set(deps)), 'invalid dependencies')
        skills[sid] = item
    visiting, visited = set(), set()

    def visit(sid):
        require(sid in skills, 'missing dependency')
        require(sid not in visiting, 'dependency cycle')
        if sid in visited:
            return
        visiting.add(sid)
        for dep in skills[sid]['requires']:
            visit(dep)
        visiting.remove(sid)
        visited.add(sid)
    for sid in skills:
        visit(sid)
    return skills


def lint_skills(root, skill_ids, *, template_root='skills'):
    """Reject the whole release unless every selected source skill passes the repository lint."""
    failures = []
    for sid in sorted(skill_ids):
        result = subprocess.run(
            [sys.executable, '-I', '-B', '-X', 'utf8', str(root / LINTER), 'lint',
             str(root / template_root / public_projection.source_id(sid)), '--style', 'numbered'],
            capture_output=True, text=True, timeout=LINT_TIMEOUT)
        if result.returncode:
            failures.append(sid + ':\n' + (result.stdout + result.stderr).strip())
    require(not failures, 'skill lint failed:\n' + '\n'.join(failures))


def retained_packages(archive_path, archive_digest, skills, removed):
    """Reuse the exact packages from a previously verified Hub snapshot."""
    if archive_path is None:
        require(archive_digest is None, 'retained archive and digest must be supplied together')
        require(not removed, 'skill removals require a retained snapshot')
        return {}, None
    require(archive_digest is not None and re.fullmatch(r'[0-9a-f]{64}', archive_digest),
            'invalid retained archive digest')
    require(archive_path.stat().st_size <= MAX_ARCHIVE, 'retained archive exceeds size limit')
    raw = archive_path.read_bytes()
    require(sha(raw) == archive_digest, 'retained archive digest mismatch')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        require(len(entries) <= MAX_ENTRIES and sum(f.file_size for f in entries) <= MAX_EXPANDED
                and len(set(archive.namelist())) == len(entries), 'invalid retained archive bounds')
        old = json.loads(archive.read('candidate/release-manifest.json'))
        lock = archive.read('candidate/source-lock.json')
        require(old['schema_version'] == SCHEMA and sha(lock) == old['source_lock_sha256'],
                'invalid retained archive provenance')
        previous_ids = [item['id'] for item in old['packages']]
        require(len(previous_ids) == len(set(previous_ids)), 'duplicate retained skill id')
        require(set(previous_ids) - set(skills) == removed,
                'removed skills must exactly match the retained IDs absent from the new recipe')
        result = {}
        for item in old['packages']:
            sid = item['id']
            if sid in removed:
                continue
            require(item['requires'] == skills[sid]['requires'], f'retained dependencies changed: {sid}')
            package_path, manifest_path = f'packages/{sid}.zip', f'manifests/{sid}.json'
            artifact = item['artifact']
            require(artifact['path'] == package_path and artifact['file_manifest'] == manifest_path,
                    'invalid retained package paths')
            package = archive.read('candidate/' + package_path)
            manifest = archive.read('candidate/' + manifest_path)
            require(record(package) == {'size': artifact['size'], 'sha256': artifact['sha256']}
                    and sha(manifest) == artifact['file_manifest_sha256'], 'retained package proof does not match')
            require(json.loads(manifest)['skill_id'] == sid, 'retained package manifest belongs to another skill')
            result[sid] = (package, manifest, artifact)
    return result, {'release_id': old['release_id'], 'archive_sha256': archive_digest,
                    'source_commit': json.loads(lock)['source_repository']['commit'],
                    'skill_ids': sorted(result)}


def git_state(root):
    def git(*args):
        return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()
    require(Path(git('rev-parse', '--show-toplevel')).resolve() == root.resolve(),
            'source must be repository root')
    return {'commit': git('rev-parse', 'HEAD'), 'dirty': bool(git('status', '--porcelain'))}


def build(root, recipe_name, release_id, *, allow_dirty=False, retained_archive=None,
          retained_digest=None, replace_skill_ids=(), remove_skill_ids=()):
    require(RELEASE.fullmatch(release_id) and '..' not in release_id, 'invalid release id')
    require(not root.is_symlink(), 'source root symlink rejected')
    state = git_state(root)
    require(allow_dirty or not state['dirty'], 'source working tree is dirty')
    captured = {}

    def source(name):
        data = read_source(root, name)
        captured[name] = data
        return data

    recipe = json.loads(source(recipe_name))
    skills = validate_recipe(recipe)
    # Trusted source is not the same as conforming content: lint before anything is packaged.
    source('src/hub-skill-release/source_names.json')
    source(LINTER)
    removed = set(remove_skill_ids)
    require(len(removed) == len(remove_skill_ids), 'duplicate removed skill id')
    inherited, retained_source = retained_packages(retained_archive, retained_digest, skills, removed)
    if removed:
        retained_source['removed_skill_ids'] = sorted(removed)
    replacements = set(replace_skill_ids)
    require(len(replacements) == len(replace_skill_ids), 'duplicate replacement skill')
    require(replacements <= set(inherited), 'replacement skill absent from retained snapshot')
    if replacements:
        retained_source['skill_ids'] = sorted(set(inherited) - replacements)
        retained_source['entrypoint_patched_skill_ids'] = sorted(replacements)
    lint_skills(root, (set(skills) - set(inherited)) | replacements)
    files, packages, all_payloads = {}, [], {}
    public = recipe_name in public_projection.PROJECTED_RECIPES
    if public:
        source('src/hub-skill-release/public_projection.py')
        if recipe_name == 'src/hub-skill-release/recipes/public.json':
            source(public_projection.VIDEO_PROJECTOR)
    for sid, item in sorted(skills.items()):
        if sid in inherited and sid not in replacements:
            package, manifest, artifact = inherited[sid]
            files['candidate/' + artifact['path']] = package
            files['candidate/' + artifact['file_manifest']] = manifest
            packages.append({'id': sid, 'version': release_id, 'requires': item['requires'],
                             'status': 'assembled', 'blockers': [], 'artifact': artifact})
            # Only the newly selected sources need projection. Include every
            # existing path when resolving links from their packed documents.
            all_payloads.update((entry['path'], b'') for entry in json.loads(manifest)['files'])
            continue
        payload = {}
        selected_files = item['files']
        if sid in replacements:
            # A maintenance patch updates entrypoint instructions only. Keep all
            # other published files byte-for-byte, including existing projections.
            with zipfile.ZipFile(io.BytesIO(inherited[sid][0])) as previous:
                payload = {entry: previous.read(entry) for entry in previous.namelist()}
            selected_files = [name for name in item['files']
                              if name in ('SKILL.md', 'agents/openai.yaml')]
            require(sid + '/SKILL.md' in payload, 'retained entrypoint missing')
        for name in selected_files:
            key = public_projection.source_path(sid, name) if public else 'skills/' + public_projection.source_id(sid) + '/' + name
            raw = public_projection.release_names(name, source(key)) if sid in public_projection.SOURCE_NAMES else source(key)
            if public and name.endswith('.md'):
                raw = public_projection.document(sid, name, raw, source_commit=state['commit'])
            elif public and public_projection.source_id(sid) == 'verdantflare-atomic-video' and name == 'scripts/video_client.py':
                raw = public_projection.video_client(root, raw)
            if sid in replacements and name == 'SKILL.md':
                # Transfer only the declared route correction into the published
                # entrypoint so newer, unrelated source links are not introduced.
                start, end = '<!-- image-routing:start -->', '<!-- image-routing:end -->'
                text = raw.decode('utf-8')
                require(text.count(start) == 1 and text.count(end) == 1,
                        'entrypoint routing patch markers missing or duplicated')
                patch = text[text.index(start):text.index(end) + len(end)]
                baseline = payload[sid + '/' + name].decode('utf-8')
                if start in baseline:
                    require(baseline.count(start) == 1 and baseline.count(end) == 1,
                            'retained routing patch markers invalid')
                    baseline = baseline[:baseline.index(start)] + patch + baseline[baseline.index(end) + len(end):]
                else:
                    heading = re.search(r'^---\n.*?^---\n', baseline, re.MULTILINE | re.DOTALL)
                    require(heading is not None, 'retained entrypoint frontmatter missing')
                    baseline = baseline[:heading.end()] + '\n' + patch + '\n' + baseline[heading.end():]
                raw = baseline.encode('utf-8')
            payload[sid + '/' + name] = raw
        all_payloads.update(payload)
        require(payload[sid + '/SKILL.md'].strip(), 'empty SKILL.md')
        package = zip_bytes(payload)
        manifest = encoded({'skill_id': sid, 'files': [
            {'path': name, **record(data)} for name, data in sorted(payload.items())]})
        archive_path, manifest_path = 'packages/' + sid + '.zip', 'manifests/' + sid + '.json'
        files['candidate/' + archive_path] = package
        files['candidate/' + manifest_path] = manifest
        packages.append({'id': sid, 'version': release_id, 'requires': item['requires'],
                         'status': 'assembled', 'blockers': [], 'artifact': {
                             'path': archive_path, **record(package), 'file_manifest': manifest_path,
                             'file_manifest_sha256': sha(manifest)}})
    if public:
        public_projection.verify_links(all_payloads)
    guides = {}
    selected = '\n'.join('- `' + sid + '`' for sid in sorted(skills))
    for name in ('Install.md', 'USER-SKILLS.md'):
        template = source('src/hub-skill-release/guides/' + name).decode()
        guides[name] = template.replace('{{release_id}}', release_id).replace('{{skills}}', selected).encode()
        require(b'{{' not in guides[name], 'unresolved guide placeholder')
    # Include the actual builder in the provenance snapshot without packaging credentials.
    source('src/hub-skill-release/build.py')
    provenance = {'schema_version': SCHEMA, 'release_id': release_id, 'source_repository': state,
                  'files': {name: record(data) for name, data in sorted(captured.items())}}
    if retained_source is not None:
        provenance['retained_snapshot'] = retained_source
    lock = encoded(provenance)
    files['candidate/source-lock.json'] = lock
    release = encoded({'schema_version': SCHEMA, 'release_id': release_id,
                       'release_stage': 'integration-candidate', 'authentication': 'unsigned',
                       'installable': False, 'public_distribution': False,
                       'source_lock_sha256': sha(lock), 'packages': packages})
    files['candidate/release-manifest.json'] = release
    for name, data in guides.items():
        files['guides/' + name] = data
    files['guides/guide-manifest.json'] = encoded({
        'release_id': release_id, 'candidate_manifest_sha256': sha(release),
        'files': {name: record(data) for name, data in guides.items()}})
    require(git_state(root) == state and all(read_source(root, name) == data
                                          for name, data in captured.items()), 'source changed during build')
    return zip_bytes(files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--recipe', default='src/hub-skill-release/recipes/artifact.json')
    parser.add_argument('--release')
    parser.add_argument('--schema', choices=['v3', 'v4'], default='v3')
    parser.add_argument('--skill')
    parser.add_argument('--version')
    parser.add_argument('--dependency-lock', type=Path)
    parser.add_argument('--dependency-directory', type=Path)
    parser.add_argument('--fetch-dependencies', action='store_true')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--allow-dirty', action='store_true', help='Local development only; Control rejects dirty inputs')
    parser.add_argument('--retained-archive', type=Path)
    parser.add_argument('--retained-digest')
    parser.add_argument('--replace-skill', action='append', default=[])
    parser.add_argument('--remove-skill', action='append', default=[])
    args = parser.parse_args()
    if args.schema == 'v4':
        import version_build
        require(not any((args.retained_archive, args.retained_digest, args.replace_skill, args.remove_skill)),
                'v4 rejects whole-snapshot replacement and removal arguments')
        identity = version_build.release_id(args.skill, args.version)
        require(args.release is None or args.release == identity, 'v4 release ID must match target identity')
        locks = version_build.strict_json(args.dependency_lock.read_bytes()) if args.dependency_lock else []
        data = version_build.build(args.source, args.recipe, args.skill, args.version, locks,
                                   allow_dirty=args.allow_dirty, dependency_directory=args.dependency_directory,
                                   fetch_dependencies=args.fetch_dependencies)
    else:
        require(args.release is not None and not any((args.skill, args.version, args.dependency_lock,
                args.dependency_directory, args.fetch_dependencies)), 'v3 requires release and rejects v4-only arguments')
        identity = args.release
        data = build(args.source, args.recipe, args.release, allow_dirty=args.allow_dirty,
                     retained_archive=args.retained_archive, retained_digest=args.retained_digest,
                     replace_skill_ids=args.replace_skill, remove_skill_ids=args.remove_skill)
    for parent in args.output.absolute().parents:
        require(not parent.is_symlink(), 'output parent symlink rejected')
    with args.output.open('xb') as output:
        output.write(data)
    print(json.dumps({'release_id': identity, **record(data)}))


if __name__ == '__main__':
    main()
