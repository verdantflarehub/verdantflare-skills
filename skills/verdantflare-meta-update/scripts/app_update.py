"""Station app update helper for the update specialist.

Subcommands cover the evidence and lifecycle steps of an app update:
Hub registration/release through the update-specialist MCP, the Studio
app-center upgrade, and read-only before/after snapshots of a channel app.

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
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlsplit

ACTIVE_STATES = ('accepted', 'running')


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

def kubectl(args, *command, check=True):
    result = subprocess.run(['kubectl', *args, *command], capture_output=True, text=True, encoding='utf-8')
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip()[-500:])
    return result.stdout


def decode_helm_release(secret):
    """Helm stores base64(gzip(json)) inside the Secret's base64 data field."""
    return json.loads(gzip.decompress(base64.b64decode(base64.b64decode(secret['data']['release']))))


def chart_file(release, name):
    for item in release.get('chart', {}).get('files') or []:
        if item.get('name') == name:
            return base64.b64decode(item['data']).decode('utf-8', 'replace')
    return None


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
    declaration = activity_declaration(chart_file(release, 'channel.yaml'))
    latest['activityDeclared'] = declaration is not None
    channel_yaml = chart_file(release, 'channel.yaml')
    latest['declaredCapabilities'] = channel_yaml.count('- capability_id:') if channel_yaml else None
    latest['valuesSha256'] = hashlib.sha256(json.dumps(release.get('config') or {}, sort_keys=True).encode()).hexdigest()
    latest['history'] = [revision_summary(item)[1] for item in items[-history:]]
    return latest, declaration


def workload_refs(args, namespace, workload):
    """PVC and Secret names referenced by the running pod (names only)."""
    pods = json.loads(kubectl(args, '-n', namespace, 'get', 'pod', '-l', f'app.kubernetes.io/name={workload}', '-o', 'json'))['items']
    if not pods:
        return {'pvcs': [], 'secrets': []}
    spec = pods[0]['spec']
    claims = sorted({v['persistentVolumeClaim']['claimName'] for v in spec.get('volumes') or [] if v.get('persistentVolumeClaim')})
    secrets = set(v['secret']['secretName'] for v in spec.get('volumes') or [] if v.get('secret'))
    for c in spec.get('containers', []) + spec.get('initContainers', []):
        secrets |= {e['secretRef']['name'] for e in c.get('envFrom') or [] if e.get('secretRef')}
        secrets |= {e['valueFrom']['secretKeyRef']['name'] for e in c.get('env') or [] if (e.get('valueFrom') or {}).get('secretKeyRef')}
    pvcs = []
    for claim in claims:
        pvc = json.loads(kubectl(args, '-n', namespace, 'get', 'pvc', claim, '-o', 'json', check=False) or '{}')
        pvcs.append({'name': claim, 'phase': (pvc.get('status') or {}).get('phase'),
                     'capacity': ((pvc.get('status') or {}).get('capacity') or {}).get('storage')})
    return {'pvcs': pvcs, 'secrets': sorted(secrets)}


def pod_state(args, namespace, workload):
    pods = json.loads(kubectl(args, '-n', namespace, 'get', 'pod', '-l', f'app.kubernetes.io/name={workload}', '-o', 'json'))['items']
    return [{'name': p['metadata']['name'], 'image': p['spec']['containers'][0]['image'].rsplit(':', 1)[-1],
             'imageDigest': next((c.get('imageID', '').rsplit('@', 1)[-1] for c in p['status'].get('containerStatuses', [])
                                  if c.get('name') == p['spec']['containers'][0]['name']), None),
             'ready': all(c.get('ready') for c in p['status'].get('containerStatuses', [])),
             'restarts': sum(c.get('restartCount', 0) for c in p['status'].get('containerStatuses', []))} for p in pods]


def management_token_env(app):
    return app.upper().replace('-', '_') + '_MANAGEMENT_TOKEN'


def activity_probe_code(port, token_env):
    return ("import os,urllib.request\n"
            f"r=urllib.request.Request('http://127.0.0.1:{int(port)}/v1/activity',headers={{'Authorization':'Bearer '+os.environ['{token_env}']}})\n"
            "try:\n print(urllib.request.urlopen(r,timeout=8).read().decode())\n"
            "except Exception as e:\n print('ERR',getattr(e,'code',''),type(e).__name__)")


def activity_state(args, namespace, workload, app, port):
    out = kubectl(args, '-n', namespace, 'exec', 'deploy/' + workload, '--', 'python', '-c',
                  activity_probe_code(port, management_token_env(app)), check=False).strip().splitlines()
    line = out[-1] if out else 'no output'
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return {'error': line}


def registry_probe_code(channel):
    """Runs inside the channel container with its own etcd client identity.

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


def registry_state(args, namespace, workload, channel):
    out = kubectl(args, '-n', namespace, 'exec', 'deploy/' + workload, '--', 'python', '-c',
                  registry_probe_code(channel), check=False).strip().splitlines()
    try:
        return json.loads(out[-1]) if out else {'error': 'no output'}
    except json.JSONDecodeError:
        return {'error': out[-1][:200]}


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
    return {'publishedVersion': record['app']['publishedVersion'], 'packageDigest': digest,
            'matchesHelm': bool(helm) and digest == helm.get('packageDigest')}


def snapshot(env, app, namespace, workload, kubectl_args):
    helm, declaration = helm_state(kubectl_args, namespace, app)
    port = (declaration or {}).get('port', 8000)
    studio = Studio(env)
    studio.login()
    mcp = studio_mcp(env)
    image_caps, _ = mcp.tool('image.capabilities')
    video_caps, _ = mcp.tool('video.capabilities')
    view = studio.view()
    consumer_services = {}
    for consumer in CONSUMER_APPS:
        try:
            consumer_services[consumer] = card_summary(pick_card(view, consumer))['service']
        except RuntimeError:
            consumer_services[consumer] = None
    return {'app': app, 'namespace': namespace, 'workload': workload,
            'takenAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'hub': hub_baseline(env, app, helm),
            'helm': helm, 'pods': pod_state(kubectl_args, namespace, workload),
            'workloadRefs': workload_refs(kubectl_args, namespace, workload),
            'consumerServices': consumer_services,
            'activity': activity_state(kubectl_args, namespace, workload, app, port),
            'registry': registry_state(kubectl_args, namespace, workload, app),
            'studio': card_summary(pick_card(view, app)),
            'consumers': consumer_view(image_caps, video_caps, app)}


def compare(before, after):
    pod = (after.get('pods') or [{}])[0]
    act_b, act_a = before.get('activity') or {}, after.get('activity') or {}
    helm = after.get('helm') or {}
    reg_b, reg_a = before.get('registry') or {}, after.get('registry') or {}
    gen = lambda r: max((i.get('generation') or 0 for i in r.get('instances') or []), default=None)
    urls = lambda r: sorted({i.get('execution_url') for i in r.get('instances') or []})
    return {
        'registry_enabled': (reg_a.get('status') or {}).get('state') == 'enabled' if 'status' in reg_a else None,
        'registry_single_instance': len(reg_a.get('instances') or []) == 1 if 'instances' in reg_a else None,
        'registry_generation': [gen(reg_b), gen(reg_a)],
        'registry_capability_entries': [sum(i.get('capabilities') or 0 for i in reg_b.get('instances') or []) if reg_b else None,
                                        sum(i.get('capabilities') or 0 for i in reg_a.get('instances') or []) if reg_a else None],
        'hub_package_matches_helm': (after.get('hub') or {}).get('matchesHelm'),
        'consumers_ready': all(v == 'ready' for v in (after.get('consumerServices') or {}).values()) if after.get('consumerServices') else None,
        'video_submittable': [(before.get('consumers') or {}).get('video_submittable'), (after.get('consumers') or {}).get('video_submittable')],
        'execution_url_unchanged': urls(reg_b) == urls(reg_a) if 'instances' in reg_a and 'instances' in reg_b else None,
        'versions_aligned': len({after['studio'].get('installed'), helm.get('appVersion'),
                                 str(pod.get('image', '')).rsplit('-v', 1)[-1]}) == 1,
        'activity_declared': helm.get('activityDeclared'),
        'pod_ready': pod.get('ready'), 'restarts': pod.get('restarts'),
        'history_kept': act_a.get('submitted_count') is not None and act_a.get('submitted_count', 0) >= act_b.get('submitted_count', 0),
        'in_flight_after': act_a.get('active_count'),
        'consumers_unchanged': before.get('consumers') == after.get('consumers'),
    }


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
        value = snapshot(env, args.app, args.namespace, args.workload or args.app + '-channel', args.kubectl_arg)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        json.dump(value, open(args.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print(json.dumps(value, ensure_ascii=False))
    elif args.command == 'compare':
        result = compare(json.load(open(args.before, encoding='utf-8')), json.load(open(args.after, encoding='utf-8')))
        print(json.dumps(result, ensure_ascii=False, indent=1))
        informational = ('restarts', 'in_flight_after', 'registry_generation', 'registry_capability_entries', 'video_submittable')
        return 0 if all(v is not False for k, v in result.items() if k not in informational) else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
