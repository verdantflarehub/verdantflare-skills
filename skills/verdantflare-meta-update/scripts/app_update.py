"""Station app update helper for the update specialist.

Subcommands cover the evidence and lifecycle steps of an app update:
Hub registration/release through the update-specialist MCP, the Studio
app-center upgrade, and read-only before/after snapshots across channel,
MCP, system, and model apps.

Writes (hub-register, hub-release, studio-upgrade) only print the request
unless --apply is given. Credentials come from the environment (optionally
loaded with --env-file) and are never printed.
"""
import argparse
import base64
import gzip
import hashlib
import http.cookiejar
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlsplit

ACTIVE_STATES = ('accepted', 'running')
APP_CATEGORIES = ('channel', 'mcp', 'system', 'model')
DEFAULT_KUBECTL_TIMEOUT = 30
DEFAULT_ETCD_NAMESPACE = 'verdantflare-station'
DEFAULT_ETCD_WORKLOAD = 'etcd-persistent'
DEFAULT_CHANNEL_READER_SECRET = 'etcd-client-channel-reader'
DEFAULT_MCP_READER_SECRET = 'etcd-client-studio'
MCP_SERVICES_PREFIX = '/verdantflare/mcp/services/'
CHANNEL_REGISTRY_PREFIX = '/verdantflare/channels/v1/'


# ---------- environment ----------

def load_env_file(path):
    values = {}
    with open(path, encoding='utf-8') as handle:
        for line in handle:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def setting(env, *names, required=True):
    for name in names:
        if env.get(name):
            return env[name]
    if required:
        raise SystemExit('missing environment value: ' + ' or '.join(names))
    return ''


def studio_origin(env):
    explicit = setting(env, 'STUDIO_URL', required=False)
    if explicit:
        return explicit.rstrip('/')
    parts = urlsplit(setting(env, 'STUDIO_MCP_URL'))
    return f'{parts.scheme}://{parts.netloc}'


# ---------- JSON-RPC MCP ----------

def parse_rpc_body(raw):
    """Accept plain JSON or an SSE stream and return the last JSON-RPC message."""
    text = raw.strip()
    if text.startswith('{'):
        return json.loads(text)
    data = [line[5:].strip() for line in text.splitlines() if line.startswith('data:')]
    if not data:
        raise ValueError('empty MCP response')
    return json.loads(data[-1])


def tool_payload(message):
    if 'error' in message:
        raise RuntimeError('MCP error: ' + json.dumps(message['error'], ensure_ascii=False)[:500])
    result = message['result']
    if result.get('structuredContent') is not None:
        return result['structuredContent'], bool(result.get('isError'))
    text = result['content'][0]['text']
    try:
        return json.loads(text), bool(result.get('isError'))
    except json.JSONDecodeError:
        return text, bool(result.get('isError'))


class Mcp:
    def __init__(self, url, token):
        self.url, self.token = url, token

    def call(self, method, params=None):
        body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}}).encode()
        request = urllib.request.Request(self.url, data=body, method='POST', headers={
            'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream'})
        with urllib.request.urlopen(request, timeout=120) as response:
            return parse_rpc_body(response.read().decode())

    def tool(self, name, arguments=None):
        return tool_payload(self.call('tools/call', {'name': name, 'arguments': arguments or {}}))


def hub(env):
    return Mcp(setting(env, 'HUB_MCP_URL'), setting(env, 'HUB_MCP_BEARER_TOKEN'))


def studio_mcp(env):
    return Mcp(setting(env, 'STUDIO_MCP_URL'), setting(env, 'STUDIO_MCP_BEARER_TOKEN'))


# ---------- Hub ----------

def hub_get(env, app):
    value, error = hub(env).tool('app_publish.get', {'app_id': app})
    if error:
        raise RuntimeError(f'app_publish.get failed: {value}')
    return value


def find_version(record, version):
    return next((v for v in record.get('versions') or [] if v.get('version') == version), None)


def register_candidate(revision, app, args):
    return {'expectedRevision': revision, 'version': {
        'version': args.version,
        'chart': {'ociRef': f'{args.oci_base.rstrip("/")}/{app}', 'version': args.chart_version,
                  'manifestDigest': args.manifest_digest, 'packageDigest': args.package_digest},
        'releaseNotes': args.notes, 'sourceRevision': args.source_revision, 'publisher': args.publisher,
        'sourceUrl': args.source_url or f'https://github.com/verdantflarehub/verdantflare-market/commit/{args.source_revision}'}}


def release_candidate(revision, registered):
    chart = registered['chart']
    return {'expectedRevision': revision, 'version': registered['version'],
            'manifestDigest': chart['manifestDigest'], 'packageDigest': chart['packageDigest']}


def run_specialist(env, app, operation, candidate, request_id, apply):
    request = {'requestId': request_id, 'objectId': app, 'operation': operation, 'candidate': candidate}
    if not apply:
        print(json.dumps({'dry_run': True, 'request': request}, ensure_ascii=False, indent=1))
        return None
    value, error = hub(env).tool('update_specialist.run', request)
    summary = value if not isinstance(value, dict) else {k: value.get(k) for k in ('taskId', 'requestId', 'stage', 'operation')}
    print(json.dumps({'isError': error, 'result': summary}, ensure_ascii=False))
    return value


# ---------- Studio ----------

class Studio:
    def __init__(self, env):
        self.origin = studio_origin(env)
        self.username = setting(env, 'STUDIO_USERNAME', 'STUDIO_TEST_USERNAME')
        self.password = setting(env, 'STUDIO_PASSWORD', 'STUDIO_TEST_PASSWORD')
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.origin + path, data=data, method=method, headers={
            'Content-Type': 'application/json', 'Origin': self.origin, 'Accept': 'application/json'})
        try:
            with self.opener.open(request, timeout=60) as response:
                return response.status, json.loads(response.read().decode() or 'null')
        except urllib.error.HTTPError as error:
            text = error.read().decode()
            try:
                return error.code, json.loads(text)
            except json.JSONDecodeError:
                return error.code, text[:500]

    def login(self):
        status, _ = self.request('POST', '/api/login', {'username': self.username, 'password': self.password})
        if status not in (200, 201):
            raise RuntimeError(f'Studio login failed: HTTP {status}')

    def view(self):
        # `partial=true` is common on a live Station (some sources lag); it is
        # reported, not waited on. Card fields used here stay authoritative.
        status, value = self.request('GET', '/studio/appcenter/v1/view')
        if status != 200:
            raise RuntimeError(f'app-center view failed: HTTP {status} {value}')
        return value


def pick_card(view, app):
    cards = [item for item in view.get('items') or [] if item.get('appId') == app]
    if len(cards) != 1:
        raise RuntimeError(f'expected one app-center card for {app}, found {len(cards)}')
    return cards[0]


def upgrade_blocker(card):
    """Reason code when an upgrade must not be submitted, else None."""
    upgrade = next((a for a in card.get('actions') or [] if a.get('id') == 'upgrade'), None)
    if (card.get('operation') or {}).get('status') in ACTIVE_STATES:
        return 'OPERATION_IN_PROGRESS'
    if not card.get('candidateVersion') or card.get('candidateVersion') == card.get('installedVersion'):
        return 'NO_NEWER_CANDIDATE'
    if upgrade is None:
        return 'UPGRADE_ACTION_ABSENT'
    if not upgrade.get('enabled'):
        return 'UPGRADE_ACTION_DISABLED:' + str(upgrade.get('reasonCode'))
    return None


def force_blocker(card):
    """Reason code when a force upgrade must not be submitted, else None.

    Core only offers the force_upgrade action after an ordinary upgrade failed
    with INSTALLATION_BUSY for the same target version.
    """
    action = next((a for a in card.get('actions') or [] if a.get('id') == 'force_upgrade'), None)
    if (card.get('operation') or {}).get('status') in ACTIVE_STATES:
        return 'OPERATION_IN_PROGRESS'
    if action is None:
        return 'FORCE_ACTION_ABSENT'
    if not action.get('enabled'):
        return 'FORCE_ACTION_DISABLED:' + str(action.get('reasonCode'))
    return None


def card_summary(card):
    upgrade = next((a for a in card.get('actions') or [] if a.get('id') == 'upgrade'), {})
    operation = card.get('operation') or {}
    return {'installed': card.get('installedVersion'), 'candidate': card.get('candidateVersion'),
            'service': (card.get('service') or {}).get('state'), 'status': card.get('statusCode'),
            'upgrade_action': 'absent' if not upgrade else ('enabled' if upgrade.get('enabled') else 'disabled'),
            'upgrade_reason': upgrade.get('reasonCode'), 'upgrade_blocker': upgrade_blocker(card),
            'force_action': 'absent' if not any(a.get('id') == 'force_upgrade' for a in card.get('actions') or []) else
                            ('enabled' if next(a for a in card['actions'] if a.get('id') == 'force_upgrade').get('enabled') else 'disabled'),
            'last_operation': {k: operation.get(k) for k in ('operationId', 'status', 'phase', 'updatedAt')}}


def prepare_body(card, request_id, force=False):
    action = 'force_upgrade' if force else 'upgrade'
    return {'schemaVersion': 1, 'requestId': request_id, 'idempotencyKey': action.replace('_', '-') + '-' + request_id,
            'cardKey': card['cardKey'], 'actionId': action, 'expectedBindingRevision': card['bindingRevision']}


def studio_upgrade(env, app, state_dir, apply, poll_seconds, force=False):
    os.makedirs(state_dir, exist_ok=True)
    state_file = os.path.join(state_dir, f'{app}.{"force-" if force else ""}operation.json')
    studio = Studio(env)
    studio.login()
    if os.path.exists(state_file):
        state = json.load(open(state_file, encoding='utf-8'))
        print(f'resuming operation {state["operationId"]} from {state_file}')
    else:
        view = studio.view()
        card = pick_card(view, app)
        summary = card_summary(card)
        blocker = force_blocker(card) if force else summary['upgrade_blocker']
        if blocker:
            print(json.dumps({'not_submitted': True, 'reason': blocker, 'card': summary}, ensure_ascii=False))
            return 1
        request_id = str(uuid.uuid4())
        body = prepare_body(card, request_id, force)
        if not apply:
            print(json.dumps({'dry_run': True, 'card': summary, 'prepare': body}, ensure_ascii=False, indent=1))
            return 0
        status, core = studio.request('POST', '/studio/appcenter/v1/commands/prepare', body)
        if status != 200:
            print(json.dumps({'prepare_failed': status, 'body': core}, ensure_ascii=False))
            return 1
        status, operation = studio.request('POST', '/studio/appcenter/v1/commands', {'schemaVersion': 1, 'prepared': core})
        if status != 202:
            print(json.dumps({'submit_failed': status, 'body': operation}, ensure_ascii=False))
            return 1
        state = {'requestId': request_id, 'operationId': operation['operation_id'], 'force': force, 'from': summary['installed'],
                 'to': core['command']['app_version'], 'submittedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
        json.dump(state, open(state_file, 'w', encoding='utf-8'))
    deadline = time.time() + poll_seconds
    operation = {}
    while time.time() < deadline:
        status, operation = studio.request('GET', f'/api/operations/{state["operationId"]}')
        if status == 200 and operation.get('status') in ('succeeded', 'failed'):
            break
        time.sleep(10)
    state['final'] = operation
    json.dump(state, open(state_file, 'w', encoding='utf-8'), ensure_ascii=False)
    print(json.dumps({k: state.get(k) for k in ('operationId', 'from', 'to')} | {
        'status': operation.get('status'), 'phase': operation.get('phase'), 'error': operation.get('error')}, ensure_ascii=False))
    return 0 if operation.get('status') == 'succeeded' else 1


# ---------- Kubernetes snapshot ----------

def _sanitize_error(text, *secrets):
    cleaned = (text or '').strip()
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, '***')
    return cleaned[-200:]


def kubectl_raw(args, *command, timeout=DEFAULT_KUBECTL_TIMEOUT):
    try:
        result = subprocess.run(['kubectl', *args, *command], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, '', 'kubectl_timeout'
    stdout = result.stdout.decode('utf-8', 'replace').replace('\r\n', '\n')
    stderr = result.stderr.decode('utf-8', 'replace').replace('\r\n', '\n')
    return result.returncode, stdout, stderr


def kubectl(args, *command, check=True, timeout=DEFAULT_KUBECTL_TIMEOUT):
    rc, stdout, stderr = kubectl_raw(args, *command, timeout=timeout)
    if check and rc:
        raise RuntimeError(stderr.strip()[-500:] or f'kubectl exited with {rc}')
    return stdout


def decode_helm_release(secret):
    """Helm stores base64(gzip(json)) inside the Secret's base64 data field."""
    return json.loads(gzip.decompress(base64.b64decode(base64.b64decode(secret['data']['release']))))


def chart_file(release, name):
    for item in release.get('chart', {}).get('files') or []:
        if item.get('name') == name:
            return base64.b64decode(item['data']).decode('utf-8', 'replace')
    return None


def rendered_deployments(release):
    """Extract rendered Deployment names from a Helm release manifest."""
    manifest = (release or {}).get('manifest') or ''
    names = []
    for doc in re.split(r'(?m)^---\s*$', manifest):
        km = re.search(r'(?m)^kind:\s*["\']?([^\s"\']+)["\']?\s*$', doc)
        if not km or km.group(1) != 'Deployment':
            continue
        meta = re.search(r'(?m)^metadata:\s*\n((?:[ \t]+.*\n?)*)', doc)
        if not meta:
            continue
        nm = re.search(r'(?m)^[ \t]+name:\s*["\']?([^\s"\']+)["\']?\s*$', meta.group(1))
        if nm:
            name = nm.group(1).strip()
            if name and name not in names:
                names.append(name)
    return names


def studio_declarations(release):
    """Summarize Studio dashboard/navigation declarations bundled in a Chart."""
    dash_raw = chart_file(release, 'studio/dashboard-declaration.json')
    nav_raw = chart_file(release, 'studio/navigation-declaration.json')
    if dash_raw is None and nav_raw is None:
        return None
    info = {'dashboard': dash_raw is not None, 'navigation': nav_raw is not None}
    if dash_raw:
        try:
            dash = json.loads(dash_raw)
            info['dashboardAppVersion'] = dash.get('appVersion')
        except json.JSONDecodeError:
            pass
    if nav_raw:
        try:
            nav = json.loads(nav_raw)
            entry = nav.get('entry') or {}
            info['navigationEntry'] = entry.get('entryId')
            info['navigationChildren'] = len(entry.get('children') or [])
        except json.JSONDecodeError:
            pass
    return info


def activity_declaration(channel_yaml):
    """Return the activity mapping from channel.yaml without a YAML dependency."""
    if not channel_yaml:
        return None
    lines = channel_yaml.splitlines()
    for index, line in enumerate(lines):
        if line.rstrip() == 'activity:':
            values = {}
            for child in lines[index + 1:]:
                if not child.startswith('  ') or not child.strip():
                    break
                key, _, value = child.strip().partition(':')
                values[key.strip()] = value.strip()
            if 'port' in values:
                values['port'] = int(values['port'])
            return values
    return None


def revision_summary(secret):
    release = decode_helm_release(secret)
    station = (release.get('config') or {}).get('station') or {}
    meta = release['chart']['metadata']
    return release, {'revision': int(secret['metadata']['labels']['version']), 'status': secret['metadata']['labels']['status'],
                     'chart': meta.get('version'), 'appVersion': meta.get('appVersion'),
                     'updated': (release.get('info') or {}).get('last_deployed'),
                     # Runtime writes the Station binding into values; a revision
                     # without it was produced outside the Studio/Runtime path.
                     'stationBound': bool(station.get('installationId')),
                     'packageDigest': station.get('packageDigest')}


def helm_state(args, namespace, app, history=5):
    items = json.loads(kubectl(args, '-n', namespace, 'get', 'secret', '-l', f'owner=helm,name={app}', '-o', 'json'))['items']
    if not items:
        return None, None
    items.sort(key=lambda s: int(s['metadata']['labels']['version']))
    release, latest = revision_summary(items[-1])
    channel_yaml = chart_file(release, 'channel.yaml')
    declaration = activity_declaration(channel_yaml)
    deployments = rendered_deployments(release)
    latest['deployment'] = next((d for d in deployments if app in d), deployments[0] if deployments else None)
    latest['studio'] = studio_declarations(release)
    latest['activityDeclared'] = declaration is not None
    latest['declaredCapabilities'] = channel_yaml.count('- capability_id:') if channel_yaml else None
    latest['valuesSha256'] = hashlib.sha256(json.dumps(release.get('config') or {}, sort_keys=True).encode()).hexdigest()
    latest['history'] = [revision_summary(item)[1] for item in items[-history:]]
    return latest, declaration


def infer_category(app, helm=None, hub_info=None, workload=None):
    """Classify an app into channel, mcp, system, or model."""
    helm = helm or {}
    hub_info = hub_info or {}
    target_wl = workload or helm.get('deployment') or ''
    if (helm.get('declaredCapabilities') is not None or helm.get('activityDeclared')
            or hub_info.get('groupId') == 'channel' or target_wl.endswith('-channel')):
        return 'channel'
    if app.endswith('-mcp') or target_wl.endswith('-mcp-server'):
        return 'mcp'
    studio_decl = helm.get('studio') or {}
    if studio_decl.get('navigation') or target_wl.startswith('app-'):
        return 'system'
    if hub_info.get('groupId') == 'system' and studio_decl.get('dashboard'):
        return 'system'
    return 'model'


def default_workload(app, category, helm=None):
    """Infer the Deployment name from the rendered Chart manifest or app category."""
    rendered = (helm or {}).get('deployment')
    if rendered:
        return rendered
    if category == 'channel':
        return f'{app}-channel'
    if category == 'mcp':
        return f'{app}-server' if app.endswith('-mcp') else f'{app}-mcp-server'
    if category == 'system':
        return f'app-{app}'
    return app


def image_tag(image_ref):
    if not image_ref:
        return ''
    without_digest = str(image_ref).split('@', 1)[0]
    return without_digest.rsplit(':', 1)[-1] if ':' in without_digest else without_digest


def normalize_version(tag):
    text = str(tag or '').strip()
    if not text:
        return ''
    if '-v' in text:
        return text.rsplit('-v', 1)[-1]
    return text[1:] if text.startswith('v') and len(text) > 1 and text[1].isdigit() else text


def deployment_state(args, namespace, workload):
    rc, out, _ = kubectl_raw(args, '-n', namespace, 'get', 'deploy', workload, '-o', 'json', timeout=20)
    if rc != 0 or not out.strip():
        return None, None
    try:
        obj = json.loads(out)
    except json.JSONDecodeError:
        return None, None
    spec = obj.get('spec') or {}
    status = obj.get('status') or {}
    replicas = 1 if spec.get('replicas') is None else int(spec['replicas'])
    ready = int(status.get('readyReplicas') or 0)
    containers = ((spec.get('template') or {}).get('spec') or {}).get('containers') or []
    img = image_tag(containers[0].get('image')) if containers else None
    return {'name': workload, 'replicas': replicas, 'readyReplicas': ready, 'image': img}, obj


def selector_expr(workload, deploy_obj=None):
    match = ((deploy_obj or {}).get('spec') or {}).get('selector', {}).get('matchLabels') or {}
    if match:
        return ','.join(f'{k}={v}' for k, v in sorted(match.items()))
    return f'app.kubernetes.io/name={workload}'


def _refs_from_pod_spec(args, namespace, spec):
    claims = sorted({v['persistentVolumeClaim']['claimName'] for v in spec.get('volumes') or [] if v.get('persistentVolumeClaim')})
    secrets = set(v['secret']['secretName'] for v in spec.get('volumes') or [] if v.get('secret'))
    for c in spec.get('containers', []) + spec.get('initContainers', []):
        secrets |= {e['secretRef']['name'] for e in c.get('envFrom') or [] if e.get('secretRef')}
        secrets |= {e['valueFrom']['secretKeyRef']['name'] for e in c.get('env') or [] if (e.get('valueFrom') or {}).get('secretKeyRef')}
    pvcs = []
    for claim in claims:
        pvc = json.loads(kubectl(args, '-n', namespace, 'get', 'pvc', claim, '-o', 'json', check=False, timeout=15) or '{}')
        pvcs.append({'name': claim, 'phase': (pvc.get('status') or {}).get('phase'),
                     'capacity': ((pvc.get('status') or {}).get('capacity') or {}).get('storage')})
    return {'pvcs': pvcs, 'secrets': sorted(secrets)}


def workload_refs(args, namespace, workload, deploy_obj=None):
    """PVC and Secret names referenced by the running pod or Deployment template (names only)."""
    sel = selector_expr(workload, deploy_obj)
    pods = json.loads(kubectl(args, '-n', namespace, 'get', 'pod', '-l', sel, '-o', 'json'))['items']
    if pods:
        return _refs_from_pod_spec(args, namespace, pods[0]['spec'])
    template_spec = ((deploy_obj or {}).get('spec') or {}).get('template', {}).get('spec')
    if template_spec:
        return _refs_from_pod_spec(args, namespace, template_spec)
    return {'pvcs': [], 'secrets': []}


def pod_state(args, namespace, workload, deploy_obj=None):
    sel = selector_expr(workload, deploy_obj)
    pods = json.loads(kubectl(args, '-n', namespace, 'get', 'pod', '-l', sel, '-o', 'json'))['items']
    return [{'name': p['metadata']['name'], 'image': image_tag(p['spec']['containers'][0]['image']),
             'imageDigest': next((c.get('imageID', '').rsplit('@', 1)[-1] for c in p['status'].get('containerStatuses', [])
                                  if c.get('name') == p['spec']['containers'][0]['name']), None),
             'ready': all(c.get('ready') for c in p['status'].get('containerStatuses', [])),
             'restarts': sum(c.get('restartCount', 0) for c in p['status'].get('containerStatuses', []))} for p in pods]


def management_token_env(app):
    return app.upper().replace('-', '_') + '_MANAGEMENT_TOKEN'


def activity_probe_code(port, token_env, path='/v1/activity'):
    safe_path = path if str(path).startswith('/') else '/' + str(path)
    return ("import os,urllib.request\n"
            f"t=os.environ.get('{token_env}','')\n"
            f"r=urllib.request.Request('http://127.0.0.1:{int(port)}{safe_path}',headers={{'Authorization':'Bearer '+t}} if t else {{}})\n"
            "try:\n print(urllib.request.urlopen(r,timeout=8).read().decode())\n"
            "except Exception as e:\n print('ERR',getattr(e,'code',''),type(e).__name__)")


def activity_shell_probe(port, path, token_env):
    """Probe the local activity endpoint without requiring python in the container."""
    safe_path = path if str(path).startswith('/') else '/' + str(path)
    url = f'http://127.0.0.1:{int(port)}{safe_path}'
    py = activity_probe_code(port, token_env, safe_path)
    return (
        f"TOK=$(printenv {token_env} 2>/dev/null || true)\n"
        f"if command -v curl >/dev/null 2>&1; then\n"
        f"  curl -fsS --max-time 8 -H \"Authorization: Bearer $TOK\" \"{url}\" 2>/dev/null || echo 'ERR curl_failed'\n"
        f"elif command -v wget >/dev/null 2>&1; then\n"
        f"  wget -qO- -T 8 --header=\"Authorization: Bearer $TOK\" \"{url}\" 2>/dev/null || echo 'ERR wget_failed'\n"
        f"elif command -v python3 >/dev/null 2>&1; then\n"
        f"  python3 -c {shlex.quote(py)}\n"
        f"elif command -v python >/dev/null 2>&1; then\n"
        f"  python -c {shlex.quote(py)}\n"
        f"else\n"
        f"  echo '__PROBE_UNAVAILABLE__'\n"
        f"  exit 127\n"
        f"fi"
    )


def _is_probe_unavailable(rc, stdout, stderr):
    combined = (stdout + '\n' + stderr).lower()
    if '__probe_unavailable__' in combined or rc in (126, 127):
        return True
    markers = ('executable file not found', 'no such file or directory', 'not found in $path',
               'container not found', 'oci runtime exec failed')
    return any(m in combined for m in markers)


def activity_state(args, namespace, workload, app, declaration=None, replicas=None, pods=None, port=None):
    if isinstance(declaration, int):
        port = declaration
        declaration = {'port': port, 'path': '/v1/activity'}
    if declaration is None and port is None:
        return {'status': 'not_applicable', 'reason': 'activity_not_declared'}
    if replicas == 0 or (pods is not None and len(pods) == 0):
        return {'status': 'skipped', 'reason': 'zero_replicas', 'replicas': 0}
    probe_port = int((declaration or {}).get('port', port or 8000))
    probe_path = (declaration or {}).get('path', '/v1/activity')
    script = activity_shell_probe(probe_port, probe_path, management_token_env(app))
    rc, out, err = kubectl_raw(args, '-n', namespace, 'exec', 'deploy/' + workload, '--', 'sh', '-c', script, timeout=20)
    lines = [line.strip() for line in out.strip().splitlines() if line.strip()]
    if _is_probe_unavailable(rc, out, err) or (rc != 0 and not lines):
        reason = 'kubectl_timeout' if rc == 124 else 'container_probe_unavailable'
        return {'status': 'probe_unavailable', 'reason': reason}
    line = lines[-1] if lines else ''
    if not line:
        return {'status': 'probe_unavailable', 'reason': 'empty_probe_output'}
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return {'status': 'error', 'error': line[:200]}


def registry_probe_code(channel):
    """Fallback probe running inside a channel container with its own etcd identity.

    Prints only registration facts (generation, execution URL, version, state),
    never credentials or capability payloads.
    """
    return ("import os,json,base64,urllib.request\n"
            "u=os.environ.get('CHANNEL_DISCOVERY_ETCD_URL','').rstrip('/');s=os.environ.get('CHANNEL_DISCOVERY_SCOPE_ID','')\n"
            "if not u or not s:\n print(json.dumps({'error':'discovery_not_configured'}));raise SystemExit\n"
            "def post(p,b,t=None):\n"
            " h={'Content-Type':'application/json'}\n"
            " if t:h['Authorization']=t\n"
            " q=urllib.request.Request(u+'/v3/'+p,data=json.dumps(b).encode(),headers=h,method='POST')\n"
            " return json.loads(urllib.request.urlopen(q,timeout=8).read())\n"
            "try:\n"
            " t=post('auth/authenticate',{'name':os.environ['ETCD_USERNAME'],'password':os.environ['ETCD_PASSWORD']})['token']\n"
            f" pre='/verdantflare/channels/v1/'+s+'/{channel}/'\n"
            " e=lambda x:base64.b64encode(x.encode()).decode()\n"
            " r=post('kv/range',{'key':e(pre),'range_end':e(pre[:-1]+chr(ord(pre[-1])+1))},t)\n"
            " out={'instances':[],'status':None}\n"
            " for kv in r.get('kvs',[]):\n"
            "  k=base64.b64decode(kv['key']).decode();v=json.loads(base64.b64decode(kv['value']))\n"
            "  if '/instances/' in k:out['instances'].append({x:v.get(x) for x in ('generation','execution_url','version','schema_version')}|{'capabilities':len(v.get('capabilities') or [])})\n"
            "  else:out['status']={x:v.get(x) for x in ('state','reason_code','revision')}\n"
            " print(json.dumps(out))\n"
            "except Exception as x:\n print(json.dumps({'error':type(x).__name__}))")


def read_etcd_secret_creds(args, secret_ns, secret_name):
    rc, out, _ = kubectl_raw(args, '-n', secret_ns, 'get', 'secret', secret_name, '-o', 'json', timeout=15)
    if rc != 0 or not out.strip():
        return None, None, 'secret_unavailable'
    try:
        data = json.loads(out).get('data') or {}
    except json.JSONDecodeError:
        return None, None, 'secret_invalid'
    u_b64 = data.get('ETCD_USERNAME') or data.get('active-username') or data.get('username')
    p_b64 = data.get('ETCD_PASSWORD') or data.get('active-password') or data.get('password')
    if not u_b64 or not p_b64:
        return None, None, 'secret_missing_fields'
    user = base64.b64decode(u_b64).decode('utf-8', 'replace').strip()
    password = base64.b64decode(p_b64).decode('utf-8', 'replace').strip()
    return user, password, None


def etcd_read_kvs(args, key, prefix=False, secret_ns=DEFAULT_ETCD_NAMESPACE, secret_name=DEFAULT_MCP_READER_SECRET,
                  etcd_ns=DEFAULT_ETCD_NAMESPACE, etcd_workload=DEFAULT_ETCD_WORKLOAD):
    """Read etcd keys outside the app container using a read-only cluster Secret."""
    user, password, cred_err = read_etcd_secret_creds(args, secret_ns, secret_name)
    if cred_err:
        return None, cred_err
    cmd = ['-n', etcd_ns, 'exec', 'deploy/' + etcd_workload, '--',
           'etcdctl', '--endpoints=http://127.0.0.1:2379', '--dial-timeout=5s', '--command-timeout=8s',
           '--user', user, '--password', password, 'get', key, '-w', 'json']
    if prefix:
        cmd.append('--prefix')
    last_err = 'etcd_query_failed'
    for attempt in range(2):
        rc, out, err = kubectl_raw(args, *cmd, timeout=20)
        if rc != 0:
            last_err = 'kubectl_timeout' if rc == 124 else (_sanitize_error(err, user, password) or 'etcd_query_failed')
        elif not out.strip():
            last_err = 'etcd_empty_output'
        else:
            try:
                payload = json.loads(out)
            except json.JSONDecodeError:
                last_err = 'etcd_invalid_json'
            else:
                if not isinstance(payload, dict) or 'header' not in payload:
                    last_err = 'etcd_incomplete_response'
                else:
                    items = []
                    for kv in payload.get('kvs') or []:
                        k = base64.b64decode(kv['key']).decode('utf-8', 'replace')
                        try:
                            v = json.loads(base64.b64decode(kv['value']).decode('utf-8', 'replace'))
                        except json.JSONDecodeError:
                            v = None
                        items.append((k, v))
                    return items, None
        if attempt == 0:
            time.sleep(1)
    return None, last_err


def parse_channel_registry_kvs(kvs, channel):
    out = {'kind': 'channel', 'source': 'etcd_readonly', 'instances': [], 'status': None}
    inst_marker = f'/{channel}/instances/'
    status_suffix = f'/{channel}/status'
    for k, v in kvs or []:
        if not isinstance(v, dict):
            continue
        if inst_marker in k:
            out['instances'].append(
                {x: v.get(x) for x in ('generation', 'execution_url', 'version', 'schema_version')}
                | {'capabilities': len(v.get('capabilities') or [])}
            )
        elif k.endswith(status_suffix):
            out['status'] = {x: v.get(x) for x in ('state', 'reason_code', 'revision')}
    return out


def parse_mcp_service_entry(key, value):
    value = value or {}
    return {
        'kind': 'mcp',
        'source': 'etcd_readonly',
        'key': key,
        'domain': value.get('domain'),
        'appId': value.get('appId') or value.get('app_id'),
        'installationId': value.get('installationId') or value.get('installation_id'),
        'endpoint': value.get('endpoint'),
        'healthEndpoint': value.get('health_endpoint'),
        'version': value.get('version'),
        'updatedAt': value.get('updated_at'),
        'toolsCount': len(value.get('tools') or []),
    }


def _channel_registry_fallback_in_container(args, namespace, workload, channel, replicas=None, pods=None):
    if replicas == 0 or (pods is not None and len(pods) == 0):
        return {'kind': 'channel', 'status': 'skipped', 'reason': 'zero_replicas', 'replicas': 0}
    code = registry_probe_code(channel)
    script = (f"if command -v python3 >/dev/null 2>&1; then python3 -c {shlex.quote(code)}; "
              f"elif command -v python >/dev/null 2>&1; then python -c {shlex.quote(code)}; "
              f"else echo '__PROBE_UNAVAILABLE__'; exit 127; fi")
    rc, out, err = kubectl_raw(args, '-n', namespace, 'exec', 'deploy/' + workload, '--', 'sh', '-c', script, timeout=20)
    lines = [line.strip() for line in out.strip().splitlines() if line.strip()]
    if _is_probe_unavailable(rc, out, err) or (rc != 0 and not lines):
        return {'kind': 'channel', 'status': 'probe_unavailable',
                'reason': 'kubectl_timeout' if rc == 124 else 'container_probe_unavailable'}
    try:
        parsed = json.loads(lines[-1])
        return {'kind': 'channel', 'source': 'container_fallback'} | parsed if isinstance(parsed, dict) else {'kind': 'channel', 'status': 'error', 'error': lines[-1][:200]}
    except json.JSONDecodeError:
        return {'kind': 'channel', 'status': 'error', 'error': lines[-1][:200]}


def registry_state(args, namespace, workload, app, category='channel', helm=None, replicas=None, pods=None,
                   etcd_ns=DEFAULT_ETCD_NAMESPACE, etcd_workload=DEFAULT_ETCD_WORKLOAD):
    if category == 'model':
        return {'kind': 'model', 'status': 'not_applicable', 'reason': 'model_app_no_direct_registry'}
    if category == 'channel':
        kvs, err = etcd_read_kvs(args, CHANNEL_REGISTRY_PREFIX, prefix=True,
                                 secret_ns=etcd_ns, secret_name=DEFAULT_CHANNEL_READER_SECRET,
                                 etcd_ns=etcd_ns, etcd_workload=etcd_workload)
        if err is None:
            parsed = parse_channel_registry_kvs(kvs, app)
            if parsed['instances'] or parsed['status'] is not None:
                return parsed
            return {'kind': 'channel', 'source': 'etcd_readonly', 'status': 'not_found', 'instances': []}
        fallback = _channel_registry_fallback_in_container(args, namespace, workload, app, replicas=replicas, pods=pods)
        if fallback.get('status') == 'probe_unavailable':
            fallback['etcdReadError'] = err
        return fallback
    if category == 'mcp':
        candidate_keys = [MCP_SERVICES_PREFIX + app]
        if app.endswith('-mcp') and len(app) > 4:
            candidate_keys.append(MCP_SERVICES_PREFIX + app[:-4])
        last_err = None
        for key in candidate_keys:
            kvs, err = etcd_read_kvs(args, key, prefix=False,
                                     secret_ns=etcd_ns, secret_name=DEFAULT_MCP_READER_SECRET,
                                     etcd_ns=etcd_ns, etcd_workload=etcd_workload)
            if err is not None:
                last_err = err
                break
            if kvs and isinstance(kvs[0][1], dict):
                return parse_mcp_service_entry(kvs[0][0], kvs[0][1])
        if last_err is not None:
            return {'kind': 'mcp', 'status': 'probe_unavailable', 'reason': last_err}
        return {'kind': 'mcp', 'source': 'etcd_readonly', 'status': 'not_found', 'key': candidate_keys[0]}
    # system app: check optional MCP service registration + bundle Studio declarations
    studio_decl = (helm or {}).get('studio')
    kvs, err = etcd_read_kvs(args, MCP_SERVICES_PREFIX + app, prefix=False,
                             secret_ns=etcd_ns, secret_name=DEFAULT_MCP_READER_SECRET,
                             etcd_ns=etcd_ns, etcd_workload=etcd_workload)
    if err is not None:
        return {'kind': 'system', 'status': 'probe_unavailable', 'reason': err, 'studio': studio_decl}
    if kvs and isinstance(kvs[0][1], dict):
        return parse_mcp_service_entry(kvs[0][0], kvs[0][1]) | {'studio': studio_decl}
    return {'kind': 'system', 'status': 'not_applicable', 'reason': 'no_mcp_service_registration', 'studio': studio_decl}


def consumer_view(image_caps, video_caps, channel):
    engines = sorted((e.get('engine'), bool(e.get('enabled')), tuple(sorted(e.get('supported_models') or [e.get('model')])))
                     for e in image_caps.get('engines') or [] if e.get('channel') == channel)
    caps = sorted((c.get('capability_id'), c.get('execution_state')) for c in
                  ((video_caps.get('catalog') or {}).get('channel_capabilities') or {}).get(channel, {}).get('capabilities') or [])
    catalog = video_caps.get('catalog') or {}
    execution = (catalog.get('execution') or {}).get(channel) or {}
    blocked = sorted({str(v.get('reason_code')) for v in execution.values() if not v.get('can_submit')})
    return {'image_engines': [[e, on, list(models)] for e, on, models in engines],
            'video_capabilities': len(caps), 'video_enabled': sum(1 for _, s in caps if s == 'enabled'),
            'video_fingerprint': hashlib.sha256(json.dumps(caps).encode()).hexdigest()[:12],
            'video_submittable': sum(1 for v in execution.values() if v.get('can_submit')), 'video_blocked_reasons': blocked,
            'video_catalog': {'state': catalog.get('state'), 'registry_state': catalog.get('registry_state'),
                              'conflicts': len([c for c in catalog.get('conflicts') or [] if channel in json.dumps(c)])}}


CONSUMER_APPS = ('image-mcp', 'video-mcp')


def hub_baseline(env, app, helm):
    if not env.get('HUB_MCP_URL') or not env.get('HUB_MCP_BEARER_TOKEN'):
        return {'error': 'hub_not_configured'}
    record = hub_get(env, app)
    published = find_version(record, record['app']['publishedVersion']) or {}
    digest = (published.get('chart') or {}).get('packageDigest')
    return {'publishedVersion': record['app']['publishedVersion'], 'groupId': record['app'].get('groupId'),
            'packageDigest': digest, 'matchesHelm': bool(helm) and digest == helm.get('packageDigest')}


def snapshot(env, app, namespace, workload, kubectl_args, category='auto',
             etcd_namespace=DEFAULT_ETCD_NAMESPACE, etcd_workload=DEFAULT_ETCD_WORKLOAD):
    helm, declaration = helm_state(kubectl_args, namespace, app)
    hub_info = hub_baseline(env, app, helm)
    resolved_category = infer_category(app, helm, hub_info, workload) if category == 'auto' else category
    resolved_workload = workload or default_workload(app, resolved_category, helm)
    deploy_summary, deploy_obj = deployment_state(kubectl_args, namespace, resolved_workload)
    pods = pod_state(kubectl_args, namespace, resolved_workload, deploy_obj=deploy_obj)
    replicas = deploy_summary['replicas'] if deploy_summary is not None else len(pods)
    studio = Studio(env)
    studio.login()
    view = studio.view()
    consumer_services = {}
    for consumer in CONSUMER_APPS:
        try:
            consumer_services[consumer] = card_summary(pick_card(view, consumer))['service']
        except RuntimeError:
            consumer_services[consumer] = None
    if resolved_category == 'channel':
        mcp = studio_mcp(env)
        image_caps, _ = mcp.tool('image.capabilities')
        video_caps, _ = mcp.tool('video.capabilities')
        consumers = consumer_view(image_caps, video_caps, app)
    else:
        consumers = {'status': 'not_applicable', 'reason': 'non_channel_app'}
    return {'app': app, 'category': resolved_category, 'namespace': namespace, 'workload': resolved_workload,
            'replicas': replicas, 'deployment': deploy_summary,
            'takenAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'hub': hub_info, 'helm': helm, 'pods': pods,
            'workloadRefs': workload_refs(kubectl_args, namespace, resolved_workload, deploy_obj=deploy_obj),
            'consumerServices': consumer_services,
            'activity': activity_state(kubectl_args, namespace, resolved_workload, app, declaration,
                                       replicas=replicas, pods=pods),
            'registry': registry_state(kubectl_args, namespace, resolved_workload, app,
                                       category=resolved_category, helm=helm, replicas=replicas, pods=pods,
                                       etcd_ns=etcd_namespace, etcd_workload=etcd_workload),
            'studio': card_summary(pick_card(view, app)),
            'consumers': consumers}


def _snapshot_category(snap):
    if snap.get('category') in APP_CATEGORIES:
        return snap['category']
    reg_kind = (snap.get('registry') or {}).get('kind')
    if reg_kind in APP_CATEGORIES:
        return reg_kind
    return 'channel'


def _activity_status(act):
    if not isinstance(act, dict) or not act:
        return 'unknown'
    if act.get('status') in ('not_applicable', 'skipped', 'probe_unavailable', 'error'):
        return act['status']
    if 'error' in act:
        return 'error'
    return 'ok'


def _registry_status(reg):
    if not isinstance(reg, dict) or not reg:
        return 'unknown'
    status = reg.get('status')
    if isinstance(status, str) and status in ('not_applicable', 'not_found', 'skipped', 'probe_unavailable', 'error'):
        return status
    if 'error' in reg:
        return 'error'
    return 'ok'


COMPARE_INFORMATIONAL = (
    'category', 'replicas', 'restarts', 'zero_replicas',
    'activity_declared', 'activity_status', 'registry_status',
    'in_flight_after', 'registry_generation', 'registry_capability_entries',
    'video_submittable', 'mcp_tools_count', 'studio_service_state',
    'navigation_declared', 'dashboard_declared',
)


def compare(before, after):
    category = _snapshot_category(after)
    pods_after = after.get('pods') or []
    pod = pods_after[0] if pods_after else {}
    act_b, act_a = before.get('activity') or {}, after.get('activity') or {}
    helm = after.get('helm') or {}
    reg_b, reg_a = before.get('registry') or {}, after.get('registry') or {}
    replicas_b = before.get('replicas')
    replicas_a = after.get('replicas')
    zero_replicas = replicas_a == 0 and not pods_after
    img_raw = pod.get('image') if pods_after else (after.get('deployment') or {}).get('image')
    versions = {
        normalize_version((after.get('studio') or {}).get('installed')),
        normalize_version(helm.get('appVersion')),
        normalize_version(img_raw),
    }
    versions_aligned = len(versions) == 1 and '' not in versions
    if zero_replicas:
        pod_ready = None
    elif pods_after:
        pod_ready = all(bool(p.get('ready')) for p in pods_after)
    else:
        pod_ready = False if (replicas_a is not None and replicas_a > 0) else None
    result = {
        'category': category,
        'replicas': [replicas_b, replicas_a],
        'zero_replicas': zero_replicas,
        'hub_package_matches_helm': (after.get('hub') or {}).get('matchesHelm'),
        'consumers_ready': all(v == 'ready' for v in (after.get('consumerServices') or {}).values()) if after.get('consumerServices') else None,
        'versions_aligned': versions_aligned,
        'activity_declared': helm.get('activityDeclared'),
        'activity_status': _activity_status(act_a),
        'registry_status': _registry_status(reg_a),
        'pod_ready': pod_ready,
        'restarts': pod.get('restarts'),
    }
    if category == 'channel':
        gen = lambda r: max((i.get('generation') or 0 for i in r.get('instances') or []), default=None)
        urls = lambda r: sorted({i.get('execution_url') for i in r.get('instances') or []})
        act_status_a = _activity_status(act_a)
        if act_status_a in ('not_applicable', 'skipped'):
            history_kept = None
        else:
            history_kept = act_a.get('submitted_count') is not None and act_a.get('submitted_count', 0) >= act_b.get('submitted_count', 0)
        reg_status_a = reg_a.get('status')
        result |= {
            'registry_enabled': reg_status_a.get('state') == 'enabled' if isinstance(reg_status_a, dict) else None,
            'registry_single_instance': len(reg_a.get('instances') or []) == 1 if 'instances' in reg_a else None,
            'registry_generation': [gen(reg_b), gen(reg_a)],
            'registry_capability_entries': [sum(i.get('capabilities') or 0 for i in reg_b.get('instances') or []) if reg_b else None,
                                            sum(i.get('capabilities') or 0 for i in reg_a.get('instances') or []) if reg_a else None],
            'video_submittable': [(before.get('consumers') or {}).get('video_submittable'), (after.get('consumers') or {}).get('video_submittable')],
            'execution_url_unchanged': urls(reg_b) == urls(reg_a) if 'instances' in reg_a and 'instances' in reg_b else None,
            'history_kept': history_kept,
            'in_flight_after': act_a.get('active_count'),
            'consumers_unchanged': before.get('consumers') == after.get('consumers'),
        }
    elif category == 'mcp':
        has_mcp_a = bool(reg_a.get('endpoint')) and _registry_status(reg_a) == 'ok'
        has_mcp_b = bool(reg_b.get('endpoint')) and _registry_status(reg_b) == 'ok'
        installed_ver = normalize_version((after.get('studio') or {}).get('installed'))
        result |= {
            'mcp_registered': has_mcp_a,
            'mcp_version_aligned': normalize_version(reg_a.get('version')) == installed_ver if has_mcp_a and installed_ver else None,
            'mcp_endpoint_unchanged': reg_b.get('endpoint') == reg_a.get('endpoint') if has_mcp_a and has_mcp_b else None,
            'mcp_tools_count': [reg_b.get('toolsCount') if has_mcp_b else None, reg_a.get('toolsCount') if has_mcp_a else None],
            'mcp_tools_nonempty': (reg_a.get('toolsCount') or 0) > 0 if has_mcp_a else False,
        }
    elif category == 'system':
        studio_decl = helm.get('studio') or {}
        has_mcp_a = reg_a.get('kind') == 'mcp' and bool(reg_a.get('endpoint')) and _registry_status(reg_a) == 'ok'
        has_mcp_b = reg_b.get('kind') == 'mcp' and bool(reg_b.get('endpoint')) and _registry_status(reg_b) == 'ok'
        installed_ver = normalize_version((after.get('studio') or {}).get('installed'))
        result |= {
            'studio_service_ready': (after.get('studio') or {}).get('service') == 'ready',
            'navigation_declared': studio_decl.get('navigation'),
            'dashboard_declared': studio_decl.get('dashboard'),
        }
        if has_mcp_a or has_mcp_b:
            result |= {
                'mcp_registered': has_mcp_a,
                'mcp_version_aligned': normalize_version(reg_a.get('version')) == installed_ver if has_mcp_a and installed_ver else None,
                'mcp_endpoint_unchanged': reg_b.get('endpoint') == reg_a.get('endpoint') if has_mcp_a and has_mcp_b else None,
                'mcp_tools_count': [reg_b.get('toolsCount') if has_mcp_b else None, reg_a.get('toolsCount') if has_mcp_a else None],
                'mcp_tools_nonempty': (reg_a.get('toolsCount') or 0) > 0 if has_mcp_a else False,
            }
    elif category == 'model':
        result |= {
            'studio_service_state': (after.get('studio') or {}).get('service'),
        }
    return result


# ---------- CLI ----------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--env-file', help='load credentials from a dotenv file instead of the process environment')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('hub-list')
    p = sub.add_parser('hub-get'); p.add_argument('app')
    p = sub.add_parser('hub-register'); p.add_argument('app')
    for name in ('--version', '--chart-version', '--manifest-digest', '--package-digest', '--source-revision'):
        p.add_argument(name, required=True)
    p.add_argument('--notes', required=True); p.add_argument('--publisher', default='VerdantFlare')
    p.add_argument('--source-url'); p.add_argument('--oci-base', default='oci://registry.verdantflare.ai/charts')
    p.add_argument('--request-id'); p.add_argument('--apply', action='store_true')
    p = sub.add_parser('hub-release'); p.add_argument('app'); p.add_argument('--version', required=True)
    p.add_argument('--request-id'); p.add_argument('--apply', action='store_true')
    p = sub.add_parser('studio-view'); p.add_argument('apps', nargs='*')
    p = sub.add_parser('studio-operation'); p.add_argument('operation_id')
    p = sub.add_parser('studio-upgrade'); p.add_argument('app'); p.add_argument('--state-dir', default='.tmp/app-update')
    p.add_argument('--poll-seconds', type=int, default=600); p.add_argument('--apply', action='store_true')
    p.add_argument('--force', action='store_true', help='admin force upgrade; only after an ordinary upgrade failed with INSTALLATION_BUSY')
    p = sub.add_parser('snapshot'); p.add_argument('app'); p.add_argument('--out', required=True)
    p.add_argument('--namespace', default='verdantflare-app'); p.add_argument('--workload')
    p.add_argument('--category', choices=('auto',) + APP_CATEGORIES, default='auto',
                   help='app category; auto infers channel/mcp/system/model from Chart, Hub, and workload')
    p.add_argument('--etcd-namespace', default=DEFAULT_ETCD_NAMESPACE)
    p.add_argument('--etcd-workload', default=DEFAULT_ETCD_WORKLOAD)
    p.add_argument('--kubectl-arg', action='append', default=[], help='repeatable, e.g. --kubectl-arg=--context=<ctx>')
    p = sub.add_parser('compare'); p.add_argument('before'); p.add_argument('after')
    args = parser.parse_args(argv)
    env = dict(os.environ) | (load_env_file(args.env_file) if args.env_file else {})

    if args.command == 'hub-list':
        value, _ = hub(env).tool('app_publish.list', {})
        items = value.get('apps') or value.get('items') or [] if isinstance(value, dict) else []
        print(json.dumps([{k: a.get(k) for k in ('appId', 'groupId', 'publishedVersion', 'enabled')} for a in items], ensure_ascii=False, indent=1))
    elif args.command == 'hub-get':
        record = hub_get(env, args.app)
        print(json.dumps({'appId': args.app, 'revision': record['app']['revision'], 'publishedVersion': record['app']['publishedVersion'],
                          'versions': [{'version': v['version'], 'chartVersion': v['chart']['version'], 'chartAppVersion': v['chart'].get('appVersion'),
                                        'manifestDigest': v['chart'].get('manifestDigest'), 'packageDigest': v['chart'].get('packageDigest'),
                                        'images': [i.get('image') for i in v.get('images') or []]} for v in record['versions']]}, ensure_ascii=False, indent=1))
    elif args.command == 'hub-register':
        record = hub_get(env, args.app)
        if find_version(record, args.version):
            raise SystemExit(f'{args.app} {args.version} is already registered; AppVersion is immutable')
        run_specialist(env, args.app, 'app.register', register_candidate(record['app']['revision'], args.app, args),
                       args.request_id or str(uuid.uuid4()), args.apply)
    elif args.command == 'hub-release':
        record = hub_get(env, args.app)
        registered = find_version(record, args.version)
        if not registered:
            raise SystemExit(f'{args.app} {args.version} is not registered')
        run_specialist(env, args.app, 'app.release', release_candidate(record['app']['revision'], registered),
                       args.request_id or str(uuid.uuid4()), args.apply)
        if args.apply:
            print('published now', hub_get(env, args.app)['app']['publishedVersion'])
    elif args.command == 'studio-view':
        studio = Studio(env); studio.login(); view = studio.view()
        apps = args.apps or [item['appId'] for item in view['items']]
        print(json.dumps({'partial': view.get('partial'), 'cards': {a: card_summary(pick_card(view, a)) for a in apps}}, ensure_ascii=False, indent=1))
    elif args.command == 'studio-operation':
        studio = Studio(env); studio.login()
        status, operation = studio.request('GET', f'/api/operations/{args.operation_id}')
        print(json.dumps({'http': status, 'operation': operation}, ensure_ascii=False, indent=1))
        return 0 if status == 200 else 1
    elif args.command == 'studio-upgrade':
        return studio_upgrade(env, args.app, args.state_dir, args.apply, args.poll_seconds, args.force)
    elif args.command == 'snapshot':
        value = snapshot(env, args.app, args.namespace, args.workload, args.kubectl_arg,
                         category=args.category, etcd_namespace=args.etcd_namespace, etcd_workload=args.etcd_workload)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, 'w', encoding='utf-8') as handle:
            json.dump(value, handle, ensure_ascii=False, indent=1)
        print(json.dumps(value, ensure_ascii=False))
    elif args.command == 'compare':
        with open(args.before, encoding='utf-8') as f_before, open(args.after, encoding='utf-8') as f_after:
            result = compare(json.load(f_before), json.load(f_after))
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0 if all(v is not False for k, v in result.items() if k not in COMPARE_INFORMATIONAL) else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
