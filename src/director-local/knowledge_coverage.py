"""Offline checks for a built director ZIP against this checkout. Never import from the ZIP."""
import argparse
import io
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile, BadZipFile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / 'verdantflare-director-local/scripts')]
import build as director
import vf

ROOT = HERE.parents[1]
NAME = director.NAME
PAGE = 'scene-examples.md'
PREFIX = 'assets/roles/'


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def git(*args):
    return subprocess.check_output(['git', '-C', ROOT, *args], text=True).strip()


def comparison(baseline):
    if baseline:
        require(re.fullmatch('[0-9a-f]{7,40}', baseline), 'use a Git commit hash for --baseline')
        return git('rev-parse', '--verify', baseline + '^{commit}')
    # A source version change is observable locally. A publication is not.
    return git('log', '-1', '--skip=1', '-G^  version:', '--format=%H', '--',
               f'src/director-local/{NAME}/SKILL.md') or None


def role_sources():
    pages = set(director.SK.glob('verdantflare-*/references/' + PAGE))
    roles = set(director.ROLES)
    missing = {p.parents[1].name.removeprefix('verdantflare-') for p in pages} - roles
    require(not missing, f'example pages outside package roles: {sorted(missing)}')
    for role in sorted(roles):
        base = director.SK / ('verdantflare-' + role)
        yield role, 'role.md', base / 'SKILL.md'
        refs = base / 'references'
        for doc in sorted(refs.rglob('*.md')):
            if 'assets' not in doc.relative_to(refs).parts and not doc.name.endswith('-source.md'):
                yield role, doc.relative_to(refs).as_posix(), doc


def unpack(package, folder):
    # Only write regular files named in the trusted recipe. ZIP paths never select imports.
    recipe = next(item for item in json.loads((HERE / 'recipe.json').read_bytes())['skills']
                  if item['id'] == NAME)
    names = set(recipe['files'])
    with ZipFile(io.BytesIO(package)) as archive:
        members = archive.namelist()
        require(len(members) == len(set(members)), 'duplicate ZIP entry')
        require(sum(i.file_size for i in archive.infolist()) <= 64 * 1024 ** 2, 'expanded ZIP too large')
        actual = set(members) - {NAME + '/Install.md', NAME + '/offline-plan.json'}
        diff = actual ^ {NAME + '/' + n for n in names}
        require(not diff, f'package inventory mismatch: {sorted(diff)[:4]}')
        for name in sorted(names):
            dest = (folder / name).resolve()
            require(dest.is_relative_to(folder), 'invalid recipe path')
            dest.parent.mkdir(parents=True, exist_ok=True)
            raw = archive.read(NAME + '/' + name)
            if name == 'SKILL.md' or name.startswith('scripts/'):
                require(raw == (HERE / NAME / name).read_bytes(), 'outdated director entry or script: ' + name)
            dest.write_bytes(raw)
    manifest = json.loads((folder / 'manifest.json').read_bytes())
    require(set(manifest['files']) == names - {'manifest.json'}, 'manifest inventory mismatch')
    require(manifest['roles'] == director.ROLES, 'manifest roles mismatch')
    # This checker runs in its own isolated process. Use the shipped verify/read/find
    # implementations from the trusted source, bound to the actual package data.
    vf.ROOT, vf.LIB = folder, folder / 'assets'
    return vf.verify()


def check_page(role, text, routes, manifest):
    def query(cmd, **kwargs):
        return vf.knowledge(SimpleNamespace(command=cmd, role=role, **kwargs), manifest)

    sections, topics = [], {}
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith('## ')]
    require(starts, f'{role}: example page has no sections')
    for start, end in zip(starts, starts[1:] + [len(lines)]):
        heading = lines[start]
        expected = '\n'.join(lines[start:end])
        require(any(line.strip() for line in lines[start+1:end]), f'{role}: empty {heading}')
        require(query('read', doc=PAGE, section=heading) == expected, f'{role}: read mismatch {heading}')
        sections.append(heading)
        for index in range(start + 1, end):
            line = lines[index]
            match = re.match(r'^\s*(?:[-*]\s+)?\*\*(.+?)\*\*', line)
            if not match or match[1].startswith(('作品分析｜', '待验证方法。')):
                continue
            term = re.split(r'（| · |。', match[1], maxsplit=1)[0].strip()
            require(term and term not in topics, f'{role}: ambiguous example title {term}')
            require(line[match.end():].strip(), f'{role}: empty example "{term}"')
            hits = query('find', term=term, limit=1)['items']
            require(hits == [dict(file=PAGE, line=index+1, section=heading, text=line)],
                    f'{role}: find "{term}" must return {PAGE}:{index+1} first')
            topics[term] = dict(line=index+1, section=heading)
    for anchor, term, entry in routes:
        require(term in topics, f'{role}: advertised topic "{term}" missing from {PAGE}')
        slug = re.sub(r'[^\w -]', '', topics[term]['section'][3:]).replace(' ', '-').lower()
        require(slug == anchor, f'{role}: "{term}" expects #{slug}, got #{anchor}')
        topics[term]['entry'] = entry
    missing = [t for t, data in topics.items() if 'entry' not in data]
    require(not missing, f'{role}: topics missing from entry: {missing}')
    return dict(sections=sections, topics=topics)


def advertised(name, raw, projected):
    for section, terms in re.findall(r'按题查\[[^\]]+\]\(scene-examples\.md#([^)]+)\)：([^。\n]+)', raw):
        require('：' + terms in projected, f'{name}: topic list lost during projection')
        for term in re.sub(r'（[^）]*）', '', terms).split('、'):
            yield section, term.strip(), name


def changed_inputs(changes, role):
    prefix = f'skills/verdantflare-{role}/'
    return sorted(n for n in changes if n == prefix + 'SKILL.md' or
                  (n.startswith(prefix + 'references/') and n.endswith('.md')
                   and '/assets/' not in n and not n.endswith('-source.md')))


def head_roles():
    """Read the committed inventory without touching a collaborator's working files."""
    files = git("ls-tree", "-r", "--name-only", "HEAD", "--", "skills").splitlines()
    for name in files:
        match = re.fullmatch(r"skills/verdantflare-([^/]+)/(SKILL.md|references/(.+[.]md))", name)
        if not match:
            continue
        role, _, doc = match.groups()
        if role not in director.ROLES:
            require(doc != PAGE, f"example page outside package roles: {role}")
            continue
        if doc and ("assets" in Path(doc).parts or doc.endswith("-source.md")):
            continue
        yield role, doc or "role.md", ROOT / name


def inspect(package, baseline=None, committed=False):
    base = comparison(baseline)
    changes = set(git('diff', '--no-renames', '--name-only', base, *(['HEAD'] if committed else []), '--', 'skills').splitlines()) if base else set()
    report = {}
    with TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        manifest = unpack(package, folder)
        if committed:
            require(manifest['skills_baseline'] == git('rev-parse', 'HEAD')
                    and not manifest['local_skill_inputs'], 'expected clean package built from HEAD')
        if base and not committed:
            changes.update(git('ls-files', '--others', '--exclude-standard', '--', 'skills').splitlines())
        inventory = set()
        routes = {}
        for role, name, src in (head_roles() if committed else role_sources()):
            info = report.setdefault(role, dict(sections=[], topics={}))
            key = PREFIX + role + '/' + name
            inventory.add(key)
            source = src.relative_to(ROOT).as_posix()
            raw = (subprocess.check_output(['git', '-C', ROOT, 'show', 'HEAD:' + source])
                   if committed else src.read_bytes())
            meta = manifest['files'].get(key, {})
            require(meta.get('source') == source and meta.get('source_sha256') == director.sha(raw),
                    f'missing or outdated role source: {source}')
            data = (folder / key).read_bytes()
            require(data == director.library(raw), 'incorrect projection: ' + key)
            routes.setdefault(role, []).extend(advertised(name, raw.decode(), data.decode()))
            if name == PAGE:
                info['page'] = key
        require(inventory == {k for k in manifest['files'] if k.startswith(PREFIX)}, 'obsolete role files')
        for role, info in report.items():
            info['changes'] = changed_inputs(changes, role) if base else None
            if 'page' in info:
                info.update(check_page(role, (folder / info['page']).read_text(), routes[role], manifest))
            else:
                require(not routes[role], f'{role}: advertised topics without examples')
    pages = sum('page' in r for r in report.values())
    require(pages == manifest['examples'], 'incorrect example count')
    return dict(version=manifest['version'], package_sha256=director.sha(package),
                skills_baseline=manifest['skills_baseline'], comparison=base,
                local_inputs=manifest['local_skill_inputs'], roles=report, pages=pages,
                sections=sum(len(r['sections']) for r in report.values()),
                topics=sum(len(r['topics']) for r in report.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', help='director ZIP or - for stdin')
    parser.add_argument('--baseline', help='compare role inputs against a skills Git commit')
    parser.add_argument('--committed', action='store_true', help='compare a release to HEAD, ignoring local edits')
    parser.add_argument('--report', type=Path, help='write detailed JSON outside the package')
    args = parser.parse_args()
    package = sys.stdin.buffer.read() if args.archive == '-' else Path(args.archive).read_bytes()
    result = inspect(package, args.baseline, args.committed)
    if args.report:
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    roles = result['roles']
    changed = ', '.join(k for k, v in roles.items() if v['changes']) or 'none'
    diff = f"vs {result['comparison'][:10]}: {changed}" if result['comparison'] else 'history unavailable'
    print(f"Director {result['version']} knowledge: {len(roles)} roles, {result['pages']} pages, "
          f"{result['sections']} sections read, {result['topics']} indexed first hits, "
          f"changed roles {diff}", file=sys.stderr)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, BadZipFile) as exc:
        sys.exit(f'Director knowledge check failed: {exc}')
