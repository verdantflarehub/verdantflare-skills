"""Station app update helper for the update specialist (pure Python 3.11+ stdlib).

Subcommands cover the evidence and lifecycle steps of an app update:
Hub registration/release through the update-specialist MCP, the Studio
app-center upgrade, and read-only before/after snapshots via the controlled
Studio AppCenter snapshot API across channel, MCP, system, and model apps.

Writes (hub-register, hub-release, studio-upgrade) only print the request
unless --apply is given. Credentials come from the environment (optionally
loaded with --env-file) and are never printed.
"""
import argparse
import hashlib
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlsplit

ACTIVE_STATES = ('accepted', 'running')
APP_CATEGORIES = ('channel', 'mcp', 'system', 'model')
CONSUMER_APPS = ('image-mcp', 'video-mcp')
ANALYSIS_CONSUMER_CHANNELS = ('google',)
LEGACY_SNAPSHOT_FLAGS = (
    '--kubectl-arg',
    '--etcd-namespace',
    '--etcd-workload',
    '--namespace',
    '--workload',
    '--category',
)
MAX_WAIT_CANDIDATE_SECONDS = 300
WAIT_CANDIDATE_POLL_SECONDS = 5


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


def hub_origin(env):
    explicit = setting(env, 'HUB_URL', required=False)
    if explicit:
        return explicit.rstrip('/')
    parts = urlsplit(setting(env, 'HUB_MCP_URL'))
    return f'{parts.scheme}://{parts.netloc}'


def login_origin(env):
    explicit = setting(env, 'LOGIN_URL', 'HUB_LOGIN_URL', required=False)
    if explicit:
        return explicit.rstrip('/')
    parts = urlsplit(hub_origin(env))
    host = parts.netloc
    if host.startswith('hub.'):
        host = 'login.' + host[4:]
    return f'{parts.scheme}://{host}'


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


def format_hub_get(app, record):
    """Project an app_publish.get record safely, including draft apps without publishedVersion."""
    app_info = record.get('app') or {}
    status = app_info.get('status') if 'status' in app_info else record.get('status')
    summary = {
        'appId': app,
        'revision': app_info.get('revision'),
        'publishedVersion': app_info.get('publishedVersion'),
        'status': status,
        'versions': [
            {
                'version': v.get('version'),
                'chartVersion': (v.get('chart') or {}).get('version'),
                'chartAppVersion': (v.get('chart') or {}).get('appVersion'),
                'manifestDigest': (v.get('chart') or {}).get('manifestDigest'),
                'packageDigest': (v.get('chart') or {}).get('packageDigest'),
                'images': [i.get('image') for i in v.get('images') or []],
            }
            for v in (record.get('versions') or [])
        ],
    }
    for key in ('visibility', 'enabled', 'disabledReason'):
        if key in app_info:
            summary[key] = app_info.get(key)
    return summary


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
    client = hub(env)
    tools = client.call('tools/list').get('result', {}).get('tools', [])
    run = next((tool for tool in tools if tool['name'] == 'update_specialist.run'), None)
    if run is None or not any(tool['name'] == 'app_publish.get' for tool in tools):
        raise RuntimeError('Hub 未向此 Token 开放应用更新流程')
    scope = run['inputSchema']['properties'].get('scope')
    if scope is not None:
        if 'app_publish' not in scope['enum']:
            raise RuntimeError('此 Token 缺少 app_publish 权限')
        request['scope'] = 'app_publish'
    if not apply:
        print(json.dumps({'dry_run': True, 'request': request}, ensure_ascii=False, indent=1))
        return None
    value, error = client.tool('update_specialist.run', request)
    if error:
        code = value.get('code', 'UNKNOWN') if isinstance(value, dict) else 'UNKNOWN'
        raise RuntimeError(f'{operation} failed: {code} (requestId={request_id})')
    summary = value if not isinstance(value, dict) else {k: value.get(k) for k in ('taskId', 'requestId', 'stage', 'operation')}
    print(json.dumps({'isError': error, 'result': summary}, ensure_ascii=False))
    return value


STUDIO_POLICY_KEYS = ('allowedGrants', 'allowedServices', 'allowedMcpTools', 'allowNavigation')


def validate_studio_policy_payload(payload):
    if not isinstance(payload, dict):
        raise ValueError('studio policy payload must be a JSON object')
    unknown = sorted(set(payload) - set(STUDIO_POLICY_KEYS))
    missing = [k for k in STUDIO_POLICY_KEYS if k not in payload]
    if unknown:
        raise ValueError('unsupported studio policy field(s): ' + ', '.join(unknown))
    if missing:
        raise ValueError('missing required studio policy field(s): ' + ', '.join(missing))
    if not isinstance(payload['allowNavigation'], bool):
        raise ValueError('allowNavigation must be a boolean')
    normalized = {}
    for key in ('allowedGrants', 'allowedServices', 'allowedMcpTools'):
        raw = payload[key]
        if not isinstance(raw, list) or not all(isinstance(item, str) and item.strip() for item in raw):
            raise ValueError(f'{key} must be a list of non-empty strings')
        normalized[key] = [item.strip() for item in raw]
    normalized['allowNavigation'] = payload['allowNavigation']
    return normalized


class HubAdmin:
    """Pure HTTPS client for Center Hub ops endpoints guarded by Login session cookies."""

    def __init__(self, env):
        self.hub_url = hub_origin(env)
        self.login_url = login_origin(env)
        self.email = setting(env, 'HUB_ADMIN_USER', 'HUB_USERNAME')
        self.password = setting(env, 'HUB_ADMIN_PASSWORD', 'HUB_PASSWORD')
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def _json_request(self, origin, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {'Origin': origin, 'Accept': 'application/json'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        request = urllib.request.Request(origin + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=60) as response:
                return response.status, json.loads(response.read().decode() or 'null')
        except urllib.error.HTTPError as error:
            text = error.read().decode('utf-8', 'replace')
            try:
                return error.code, json.loads(text)
            except json.JSONDecodeError:
                return error.code, text[:500]

    def login(self):
        status, body = self._json_request(self.login_url, 'POST', '/api/auth/sign-in',
                                          {'email': self.email, 'password': self.password})
        if status not in (200, 201):
            code = body.get('code', '') if isinstance(body, dict) else ''
            raise RuntimeError(f'Hub login failed: HTTP {status} {code}'.strip())

    def get_studio_policy(self, app):
        status, value = self._json_request(self.hub_url, 'GET', f'/api/control/ops/v2/studio-policies/{app}')
        if status == 200 and isinstance(value, dict):
            return 200, {'exists': True} | value
        if status == 404:
            return 404, {'appId': app, 'exists': False, 'error': value}
        raise RuntimeError(f'get studio policy failed for {app}: HTTP {status} {value}')

    def put_studio_policy(self, app, payload):
        normalized = validate_studio_policy_payload(payload)
        status, value = self._json_request(self.hub_url, 'PUT', f'/api/control/ops/v2/studio-policies/{app}', normalized)
        if status not in (200, 201) or not isinstance(value, dict):
            raise RuntimeError(f'put studio policy failed for {app}: HTTP {status} {value}')
        return value


def hub_studio_policy_command(env, app, put_file=None, apply=False):
    if put_file:
        with open(put_file, encoding='utf-8') as handle:
            normalized = validate_studio_policy_payload(json.load(handle))
        if not apply:
            print(json.dumps({
                'dry_run': True,
                'method': 'PUT',
                'path': f'/api/control/ops/v2/studio-policies/{app}',
                'payload': normalized,
            }, ensure_ascii=False, indent=1))
            return 0
        admin = HubAdmin(env)
        admin.login()
        written = admin.put_studio_policy(app, normalized)
        _, readback = admin.get_studio_policy(app)
        verified = (
            readback.get('exists') is True
            and readback.get('allowNavigation') == normalized['allowNavigation']
            and sorted(readback.get('allowedGrants') or []) == sorted(normalized['allowedGrants'])
            and sorted(readback.get('allowedServices') or []) == sorted(normalized['allowedServices'])
            and sorted(readback.get('allowedMcpTools') or []) == sorted(normalized['allowedMcpTools'])
        )
        print(json.dumps({'verified': verified, 'written': written, 'readback': readback}, ensure_ascii=False, indent=1))
        return 0 if verified else 1
    admin = HubAdmin(env)
    admin.login()
    _, policy = admin.get_studio_policy(app)
    print(json.dumps(policy, ensure_ascii=False, indent=1))
    return 0


# ---------- Studio ----------

class Studio:
    def __init__(self, env):
        self.origin = studio_origin(env)
        self.username = setting(env, 'STUDIO_USERNAME', 'STUDIO_TEST_USERNAME')
        self.password = setting(env, 'STUDIO_PASSWORD', 'STUDIO_TEST_PASSWORD')
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {'Origin': self.origin, 'Accept': 'application/json'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        request = urllib.request.Request(self.origin + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=60) as response:
                return response.status, json.loads(response.read().decode() or 'null')
        except urllib.error.HTTPError as error:
            text = error.read().decode('utf-8', 'replace')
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

    def app_snapshot(self, app):
        status, value = self.request('GET', f'/studio/appcenter/v1/apps/{app}/snapshot')
        if status == 200 and isinstance(value, dict):
            return value
        code = value.get('code', '') if isinstance(value, dict) else ''
        raise RuntimeError(format_snapshot_error(app, status, code))

    def navigation(self):
        status, value = self.request('GET', '/studio/navigation')
        if status == 200 and isinstance(value, dict):
            return value
        raise RuntimeError(f'studio navigation failed: HTTP {status} {value}')


def navigation_app_summary(nav, app):
    mode = nav.get('mode') if isinstance(nav, dict) else None
    entries = ((nav.get('projection') or {}).get('entries') or []) if isinstance(nav, dict) else []
    diagnostics = (nav.get('diagnostics') or []) if isinstance(nav, dict) else []
    entry = next((item for item in entries if item.get('appId') == app), None)
    diag = next((item.get('code') for item in diagnostics if item.get('appId') == app), None)
    children = [
        {
            'entryId': child.get('entryId'),
            'title': child.get('title'),
            'route': child.get('route'),
            'order': child.get('order'),
        }
        for child in ((entry.get('children') or []) if entry else [])
    ]
    return {
        'mode': mode,
        'present': entry is not None,
        'appVersion': entry.get('appVersion') if entry else None,
        'entryId': entry.get('entryId') if entry else None,
        'title': entry.get('title') if entry else None,
        'group': entry.get('group') if entry else None,
        'availability': entry.get('availability') if entry else None,
        'pinned': entry.get('pinned') if entry else None,
        'childrenCount': len(children),
        'children': children,
        'diagnostic': diag,
    }


def format_studio_nav(nav, apps=None):
    if apps:
        by_app = {app: navigation_app_summary(nav, app) for app in apps}
        return {
            'mode': nav.get('mode'),
            'preferenceRevision': nav.get('preferenceRevision'),
            'apps': by_app,
            'missing': [app for app, item in by_app.items() if not item['present']],
            'diagnostics': [d for d in (nav.get('diagnostics') or []) if d.get('appId') in set(apps)],
        }
    entries = (nav.get('projection') or {}).get('entries') or []
    return {
        'mode': nav.get('mode'),
        'preferenceRevision': nav.get('preferenceRevision'),
        'entries': [navigation_app_summary(nav, item.get('appId')) | {'appId': item.get('appId')} for item in entries],
        'diagnostics': nav.get('diagnostics') or [],
    }


def format_snapshot_error(app, http_status, code):
    """Interpret Studio snapshot errors strictly by business code."""
    messages = {
        'SNAPSHOT_UNSUPPORTED': 'Studio/Core/Runtime does not support the read-only snapshot API yet (upgrade Runtime -> Core -> Studio)',
        'APP_NOT_INSTALLED': f'application {app} is not installed on this station/organization',
        'FORBIDDEN': 'insufficient permissions (requires admin + app:read + app:manage)',
        'PERMISSION_DENIED': 'request denied by Studio origin/session policy or missing permissions',
        'UNAUTHENTICATED': 'Studio session is unauthenticated or expired',
        'INVALID_APP_ID': f'invalid application identifier: {app}',
        'SNAPSHOT_BINDING_MISMATCH': f'installation binding or template digest mismatch for {app}',
        'SNAPSHOT_INVALID_PAYLOAD': 'invalid or oversized snapshot payload returned by runtime',
        'SNAPSHOT_UNAVAILABLE': 'snapshot dependency is temporarily unavailable',
    }
    detail = messages.get(code, 'unexpected snapshot API error')
    label = code or f'HTTP_{http_status}'
    return f'app snapshot failed [{label}] (HTTP {http_status}): {detail}'


class CardNotFoundError(RuntimeError):
    pass


class DuplicateCardError(RuntimeError):
    pass


def pick_card(view, app):
    cards = [item for item in view.get('items') or [] if item.get('appId') == app]
    if len(cards) == 0:
        raise CardNotFoundError(f'app-center card not found for {app}')
    if len(cards) > 1:
        raise DuplicateCardError(f'expected one app-center card for {app}, found {len(cards)}')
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


def install_blocker(card):
    action = next((a for a in card.get('actions') or [] if a.get('id') == 'install'), None)
    op = card.get('operation') or {}
    if op.get('status') in ACTIVE_STATES:
        return 'OPERATION_IN_PROGRESS'
    if card.get('installedVersion'):
        status_code = str(card.get('statusCode') or '').lower()
        if op.get('status') == 'failed' or status_code in ('failed', 'install_failed', 'error'):
            return 'INSTALLATION_FAILED'
        return 'ALREADY_INSTALLED'
    if action is None:
        return 'INSTALL_ACTION_ABSENT'
    if not action.get('enabled'):
        return 'INSTALL_ACTION_DISABLED:' + str(action.get('reasonCode'))
    return None


def card_summary(card):
    install = next((a for a in card.get('actions') or [] if a.get('id') == 'install'), {})
    upgrade = next((a for a in card.get('actions') or [] if a.get('id') == 'upgrade'), {})
    operation = card.get('operation') or {}
    return {'installed': card.get('installedVersion'), 'candidate': card.get('candidateVersion'),
            'service': (card.get('service') or {}).get('state'), 'status': card.get('statusCode'),
            'install_action': 'absent' if not install else ('enabled' if install.get('enabled') else 'disabled'),
            'install_reason': install.get('reasonCode'), 'install_blocker': install_blocker(card),
            'upgrade_action': 'absent' if not upgrade else ('enabled' if upgrade.get('enabled') else 'disabled'),
            'upgrade_reason': upgrade.get('reasonCode'), 'upgrade_blocker': upgrade_blocker(card),
            'last_operation': {k: operation.get(k) for k in ('operationId', 'status', 'phase', 'updatedAt')}}


def prepare_body(card, request_id, action=None):
    resolved = action or 'upgrade'
    return {'schemaVersion': 1, 'requestId': request_id, 'idempotencyKey': resolved.replace('_', '-') + '-' + request_id,
            'cardKey': card['cardKey'], 'actionId': resolved, 'expectedBindingRevision': card['bindingRevision']}


def _recover_unknown_submission(studio, command, previous_op_id):
    """Only resume our own operation after an ambiguous response, never resubmit."""
    try:
        card = pick_card(studio.view(), command['app_id'])
        op_id = (card.get('operation') or {}).get('operationId')
        if not op_id or op_id == previous_op_id:
            return None
        status, receipt = studio.request('GET', f'/api/operations/{op_id}')
        if status != 200 or not isinstance(receipt, dict) or receipt.get('operation_id') != op_id:
            return None
        for key in ('request_id', 'organization_id', 'station_id', 'app_id', 'app_version', 'action'):
            if not command.get(key) or receipt.get(key) != command[key]:
                return None
        return op_id
    except Exception:
        return None


def checked_prepare(studio, view, card, body, target_version, manifest_digest):
    """Bind a new command to the caller's release, the selected card and the current scope."""
    def reject(reason):
        print(json.dumps({'not_submitted': True, 'reason': reason}))
        return None

    if not target_version or card.get('candidateVersion') != target_version:
        return reject('TARGET_VERSION_REQUIRED' if not target_version else 'TARGET_VERSION_CHANGED')
    scope = view.get('scope') or {}
    helm = card.get('helm') or {}
    digest = helm.get('manifestDigest') if isinstance(helm, dict) else None
    if (not isinstance(digest, str) or not re.fullmatch('sha256:[a-f0-9]{64}', digest)
            or (manifest_digest is not None and digest != manifest_digest)):
        return reject('RELEASE_DIGEST_MISSING_OR_CHANGED')
    installation = card.get('installation')
    installing = body['actionId'] == 'install'
    if installing:
        if installation is not None:
            return reject('INSTALLATION_ALREADY_BOUND')
        installation = {}
    elif (not isinstance(installation, dict) or not installation.get('installationId')
          or type(installation.get('revision')) is not int or installation['revision'] < 1):
        return reject('INSTALLATION_NOT_BOUND')
    if not scope.get('organizationId') or not scope.get('stationId'):
        return reject('SCOPE_NOT_BOUND')

    status, core = studio.request('POST', '/studio/appcenter/v1/commands/prepare', body)
    if status != 200:
        return reject('PREPARE_FAILED_' + str(status))
    if not isinstance(core, dict) or core.get('schemaVersion') != 1:
        return reject('INVALID_PREPARED_COMMAND')
    command = {'app_id': card['appId'], 'app_version': target_version,
               'request_id': body['requestId'], 'idempotency_key': body['idempotencyKey'],
               'action': 'install' if installing else 'upgrade',
               'organization_id': scope['organizationId'], 'station_id': scope['stationId']}
    expected = {'appVersion': target_version, 'releaseDigest': digest,
                'installationId': installation.get('installationId'),
                'installationRevision': installation.get('revision')}
    for section, fields in (('command', command), ('expected', expected)):
        actual = core.get(section)
        if not isinstance(actual, dict) or any(
                key not in actual or type(actual[key]) is not type(value) or actual[key] != value
                for key, value in fields.items()):
            return reject('PREPARED_TARGET_CHANGED')
    basis = core['expected'].get('forceBasisOperationId')
    if basis is not None:
        return reject('UNEXPECTED_FORCE_UPGRADE')
    return core


def _submit_v2_command(studio, app, action, core, prev_op_id):
    """Fallback to AppCenter v2 atomic submit when v1 returns 409 APPCENTER_BINDING_CHANGED."""
    v2_status, v2_view = studio.request('GET', '/studio/appcenter/v2/view')
    if v2_status != 200 or not isinstance(v2_view, dict):
        return None
    matches = [item for item in (v2_view.get('items') or []) if isinstance(item, dict) and item.get('appId') == app]
    if len(matches) != 1:
        return None
    v2_card = matches[0]
    target_version = core['command']['app_version']
    card_key = v2_card.get('cardKey')
    revision = v2_card.get('revision')
    actions = v2_card.get('actions') or []
    action_enabled = any(isinstance(a, dict) and a.get('kind') == action and a.get('enabled') is True for a in actions)
    if not card_key or not revision or v2_card.get('candidateVersion') != target_version or not action_enabled:
        return None
    v2_key = ('v2-' + core['command']['idempotency_key'])[:128]
    payload = {
        'schemaVersion': 2,
        'requestId': core['command']['request_id'],
        'idempotencyKey': v2_key,
        'cardKey': card_key,
        'action': action,
        'expectedRevision': revision,
        'targetVersion': target_version,
    }
    status, operation = studio.request('POST', '/studio/appcenter/v2/commands', payload)
    op_id = (operation.get('operationId')
             if status == 202 and isinstance(operation, dict) and operation.get('status') == 'accepted' else None)
    if not op_id and status in (502, 503) and isinstance(operation, dict) and operation.get('code') == 'APPCENTER_SUBMISSION_UNKNOWN':
        v2_cmd = dict(core['command'], idempotency_key=v2_key)
        op_id = _recover_unknown_submission(studio, v2_cmd, prev_op_id)
    return status, operation, op_id


def studio_install(env, app, state_dir, apply, poll_seconds, wait_candidate_seconds=0, new_operation=False,
                   target_version=None, manifest_digest=None):
    if wait_candidate_seconds < 0 or wait_candidate_seconds > MAX_WAIT_CANDIDATE_SECONDS:
        raise SystemExit(f'--wait-candidate-seconds must be between 0 and {MAX_WAIT_CANDIDATE_SECONDS}')
    os.makedirs(state_dir, exist_ok=True)
    state_file = os.path.join(state_dir, f'{app}.install-operation.json')
    studio = Studio(env)
    studio.login()
    if os.path.exists(state_file) and not new_operation:
        with open(state_file, encoding='utf-8') as handle:
            state = json.load(handle)
        if ((target_version and state.get('to') != target_version)
                or (manifest_digest and state.get('manifestDigest') != manifest_digest)):
            print(json.dumps({'not_submitted': True, 'reason': 'SAVED_TARGET_DIFFERS'}))
            return 1
        final_op = state.get('final') if isinstance(state.get('final'), dict) else {}
        if final_op.get('status') in ('succeeded', 'failed'):
            print(json.dumps({
                'resumed_terminal': True,
                'operationId': state.get('operationId'),
                'from': state.get('from'),
                'to': state.get('to'),
                'status': final_op.get('status'),
                'phase': final_op.get('phase'),
                'error': final_op.get('error'),
                'hint': 'previous install operation already reached terminal state; pass --new (or move state file) to submit a new operation',
            }, ensure_ascii=False))
            return 0 if final_op.get('status') == 'succeeded' else 1
        print(f'resuming install operation {state["operationId"]} from {state_file}')
    else:
        deadline_wait = time.monotonic() + wait_candidate_seconds
        card = None
        summary = None
        blocker = None
        while True:
            view = studio.view()
            try:
                card = pick_card(view, app)
                summary = card_summary(card)
                blocker = summary['install_blocker']
            except DuplicateCardError:
                print(json.dumps({'not_submitted': True, 'reason': 'DUPLICATE_CARDS', 'card': None}, ensure_ascii=False))
                return 1
            except CardNotFoundError:
                card = None
                summary = None
                blocker = 'APP_CARD_NOT_VISIBLE'
            if blocker in ('APP_CARD_NOT_VISIBLE', 'INSTALL_ACTION_ABSENT') and wait_candidate_seconds > 0:
                remaining = deadline_wait - time.monotonic()
                if remaining <= 0:
                    print(json.dumps({'not_submitted': True, 'reason': blocker + '_TIMEOUT', 'card': summary}, ensure_ascii=False))
                    return 1
                time.sleep(min(WAIT_CANDIDATE_POLL_SECONDS, remaining))
                continue
            break
        if blocker:
            print(json.dumps({'not_submitted': True, 'reason': blocker, 'card': summary}, ensure_ascii=False))
            return 1
        request_id = str(uuid.uuid4())
        body = prepare_body(card, request_id, action='install')
        if not apply:
            print(json.dumps({'dry_run': True, 'card': summary, 'prepare': body}, ensure_ascii=False, indent=1))
            return 0
        prev_op_id = (summary.get('last_operation') or {}).get('operationId') if isinstance(summary, dict) else None
        core = checked_prepare(studio, view, card, body, target_version, manifest_digest)
        if core is None:
            return 1
        status, operation = studio.request('POST', '/studio/appcenter/v1/commands', {'schemaVersion': 1, 'prepared': core})
        op_id = operation.get('operation_id') if status == 202 and isinstance(operation, dict) else None
        if not op_id and status == 409 and isinstance(operation, dict) and operation.get('code') == 'APPCENTER_BINDING_CHANGED':
            v2_result = _submit_v2_command(studio, app, 'install', core, prev_op_id)
            if v2_result is not None:
                status, operation, op_id = v2_result
        if not op_id and status in (502, 503) and isinstance(operation, dict) and operation.get('code') == 'APPCENTER_SUBMISSION_UNKNOWN':
            op_id = _recover_unknown_submission(studio, core['command'], prev_op_id)
        if not op_id:
            print(json.dumps({'submit_failed': status, 'requestId': request_id, 'body': operation}, ensure_ascii=False))
            return 1
        state = {'requestId': request_id, 'operationId': op_id, 'action': 'install', 'from': None,
                 'to': core['command']['app_version'], 'manifestDigest': core['expected']['releaseDigest'],
                 'submittedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
        with open(state_file, 'w', encoding='utf-8') as handle:
            json.dump(state, handle)
    deadline = time.time() + poll_seconds
    operation = {}
    while time.time() < deadline:
        status, operation = studio.request('GET', f'/api/operations/{state["operationId"]}')
        if status == 200 and operation.get('status') in ('succeeded', 'failed'):
            break
        time.sleep(10)
    state['final'] = operation
    with open(state_file, 'w', encoding='utf-8') as handle:
        json.dump(state, handle, ensure_ascii=False)
    print(json.dumps({k: state.get(k) for k in ('operationId', 'from', 'to')} | {
        'status': operation.get('status'), 'phase': operation.get('phase'), 'error': operation.get('error')}, ensure_ascii=False))
    return 0 if operation.get('status') == 'succeeded' else 1


def build_publish_payload(app, listing, args):
    oci_base = args.oci_base.rstrip('/')
    version_obj = {
        'version': args.version,
        'chart': {
            'ociRef': f'{oci_base}/{app}',
            'version': args.chart_version,
            'manifestDigest': args.manifest_digest,
            'packageDigest': args.package_digest,
        },
        'releaseNotes': args.notes,
        'sourceRevision': args.source_revision,
        'publisher': args.publisher,
        'sourceUrl': args.source_url or f'https://github.com/verdantflarehub/verdantflare-market/commit/{args.source_revision}',
    }
    if getattr(args, 'upstream_version', None):
        version_obj['upstreamVersion'] = args.upstream_version
    if getattr(args, 'license_id', None):
        version_obj['licenseId'] = args.license_id
    if getattr(args, 'license_url', None):
        version_obj['licenseUrl'] = args.license_url
    payload = dict(listing)
    payload['appId'] = app
    payload['version'] = version_obj
    payload['organizationIds'] = list(args.org)
    payload['expectedRevision'] = int(args.expected_revision)
    return payload


def studio_upgrade(env, app, state_dir, apply, poll_seconds, require_idle=False, wait_candidate_seconds=0,
                   target_version=None, manifest_digest=None):
    """Use only the discovered Station tool. Never change keys on an uncertain submit."""
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', app):
        raise ValueError('INVALID_APP')
    if not 0 <= wait_candidate_seconds <= MAX_WAIT_CANDIDATE_SECONDS:
        raise ValueError('INVALID_WAIT')
    name = 'appcenter.upgrade'
    client = studio_mcp(env)
    catalog, error = client.tool('studio.discover_tools', {'name': name, 'include_schema': True})
    if error or not isinstance(catalog, dict) or not any(t.get('name') == name for t in catalog.get('tools', [])):
        raise RuntimeError('STATION_UPGRADE_TOOL_UNAVAILABLE')

    def invoke(phase, **args):
        return client.tool('studio.invoke_tool', {'name': name, 'arguments': {'phase': phase, **args}})

    def report(**fields):
        print(json.dumps(fields, ensure_ascii=False), flush=True)

    path = os.path.join(state_dir, app + '.upgrade.json')
    previous = [p for p in (path, os.path.join(state_dir, app + '.operation.json'),
                            os.path.join(state_dir, app + '.force-operation.json')) if os.path.exists(p)]
    state = None
    for old_path in previous:
        with open(old_path, encoding='utf-8') as handle:
            old = json.load(handle)
        terminal = (old.get('final') or {}).get('status') in ('failed', 'succeeded', 'rejected')
        if terminal and (old_path != path or (target_version and old.get('to') != target_version)):
            continue
        if state or (target_version and old.get('to') != target_version) or (
                manifest_digest and old.get('manifestDigest') != manifest_digest):
            raise RuntimeError('SAVED_TARGET_DIFFERS')
        state = old
        path = old_path
        if (old.get('final') or {}).get('status') == 'rejected':
            report(not_submitted=True, reason='PREVIOUS_REJECTION_RECHECK_TARGET')
            return 1

    def save(first=False):
        os.makedirs(state_dir, exist_ok=True)
        tmp = path + '.' + uuid.uuid4().hex
        with open(tmp, 'x', encoding='utf-8') as handle:
            json.dump(state, handle)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            if first:
                os.link(tmp, path)
            else:
                os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    if state is None:
        if not target_version:
            raise ValueError('TARGET_VERSION_REQUIRED')
        target = {'appId': app, 'targetVersion': target_version}
        until = time.monotonic() + wait_candidate_seconds
        while True:
            preview, error = invoke('preview', **target)
            if not error:
                break
            remaining = until - time.monotonic()
            if remaining <= 0 or not isinstance(preview, dict) or preview.get('code') != 'CANDIDATE_UNAVAILABLE':
                report(not_submitted=True, reason='NO_NEWER_CANDIDATE_TIMEOUT'
                       if wait_candidate_seconds and isinstance(preview, dict) and preview.get('code') == 'CANDIDATE_UNAVAILABLE'
                       else 'PREVIEW_UNAVAILABLE')
                return 1
            time.sleep(min(5, remaining))
        if (not isinstance(preview, dict) or preview.get('cardKey') != app or preview.get('targetVersion') != target_version
                or not all(preview.get(k) for k in ('currentVersion', 'installationId', 'expectedRevision', 'previewToken', 'checkedAt'))
                or not all(re.fullmatch('sha256:[0-9a-f]{64}', preview.get(k, '')) for k in ('manifestDigest', 'packageDigest'))
                or (manifest_digest and preview['manifestDigest'] != manifest_digest)):
            raise RuntimeError('PREVIEW_BINDING_CHANGED')
        activity = preview.get('activity') or {}
        count = activity.get('count')
        idle = activity.get('state') == 'idle' and type(count) is int and count == 0
        if idle:
            notice = '当前无在途任务'
        elif activity.get('state') == 'busy' and type(count) is int and count > 0:
            notice = f'有 {count} 个在途任务，升级可能中断任务'
        else:
            notice = '任务状态未知，升级可能中断任务'
        report(**{k: preview[k] for k in ('installationId', 'currentVersion', 'targetVersion', 'checkedAt')},
               appId=app, notice=notice, reason=activity.get('reason'), deferred=require_idle and not idle)
        if not apply or (require_idle and not idle):
            return int(apply)
        state = {'from': preview['currentVersion'], 'to': target_version, 'manifestDigest': preview['manifestDigest'],
                 'installationId': preview['installationId'], 'idempotencyKey': 'upgrade-' + uuid.uuid4().hex,
                 'requireIdle': require_idle}
        if os.path.exists(path):
            # Keep completed receipts when progressing to another target.
            with open(path, encoding='utf-8') as handle:
                prior = json.load(handle)
            if (prior.get('final') or {}).get('status') not in ('failed', 'succeeded', 'rejected'):
                raise RuntimeError('UNRESOLVED_OPERATION')
            os.rename(path, path + '.' + uuid.uuid4().hex)
        save(first=True)
        try:
            result, error = invoke('apply', **target, previewToken=preview['previewToken'],
                                   expectedRevision=preview['expectedRevision'], idempotencyKey=state['idempotencyKey'],
                                   requireIdle=require_idle)
        except (OSError, ValueError, RuntimeError):
            result, error = {}, True
        if error and isinstance(result, dict) and result.get('code') in ('UPGRADE_REJECTED', 'PERMISSION_DENIED'):
            state['final'] = {'status': 'rejected'}
            save()
            report(not_submitted=True, reason=result['code'])
            return 1
        if not error and isinstance(result, dict) and result.get('operationId'):
            state['operationId'] = result['operationId']
            save()

    deadline = time.monotonic() + max(0, poll_seconds)
    while True:
        lookup = ({'operationId': state['operationId']} if state.get('operationId')
                  else {'idempotencyKey': state['idempotencyKey']})
        try:
            result, error = invoke('status', **lookup)
        except (OSError, RuntimeError, ValueError):
            result, error = {}, True
        if not error and isinstance(result, dict):
            op = result.get('operation') or {}
            if ((state.get('installationId') and result.get('installationId') != state['installationId'])
                    or (state.get('manifestDigest') and result.get('manifestDigest') != state['manifestDigest'])
                    or op.get('app_id') != app or op.get('app_version') != state['to'] or not op.get('operation_id')
                    or state.get('operationId', op['operation_id']) != op['operation_id']):
                raise RuntimeError('OPERATION_BINDING_CHANGED')
            state['operationId'] = op['operation_id']
            state['final'] = {k: op.get(k) for k in ('status', 'phase')}
            save()
            report(operationId=op['operation_id'], target=state['to'], status=op.get('status'),
                   execution=result.get('execution'), taskResult=result.get('taskResult', 'unverified'))
            if op.get('status') in ('succeeded', 'failed'):
                return int(op['status'] != 'succeeded' or result.get('installedVersion') != state['to']
                           or result.get('installationState') != 'installed')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            report(status='unconfirmed', **lookup)
            return 1
        time.sleep(min(5, remaining))


# ---------- Pure HTTPS Snapshot & Compare ----------

def normalize_version(tag):
    text = str(tag or '').strip()
    if not text:
        return ''
    if '-v' in text:
        return text.rsplit('-v', 1)[-1]
    return text[1:] if text.startswith('v') and len(text) > 1 and text[1].isdigit() else text


def world_analysis_view(mcp):
    try:
        caps, is_err = mcp.tool('world.analyze', {'mode': 'capabilities'})
    except Exception as exc:
        return {'status': 'unavailable', 'enabled': False, 'error': f'{type(exc).__name__}: {str(exc)[:160]}'}
    if is_err or not isinstance(caps, dict):
        detail = json.dumps(caps, ensure_ascii=False)[:160] if not isinstance(caps, str) else caps[:160]
        return {'status': 'unavailable', 'enabled': False, 'error': detail}
    return {
        'status': 'ok',
        'enabled': bool(caps.get('enabled')),
        'models': sorted(caps.get('models') or []),
        'input_mime_types': sorted(caps.get('input_mime_types') or []),
        'max_media_bytes': caps.get('max_media_bytes'),
    }


def consumer_view(image_caps, video_caps, channel, world_analysis=None):
    engines = sorted((e.get('engine'), bool(e.get('enabled')), tuple(sorted(e.get('supported_models') or [e.get('model')])))
                     for e in image_caps.get('engines') or [] if e.get('channel') == channel)
    caps = sorted((c.get('capability_id'), c.get('execution_state')) for c in
                  ((video_caps.get('catalog') or {}).get('channel_capabilities') or {}).get(channel, {}).get('capabilities') or [])
    catalog = video_caps.get('catalog') or {}
    execution = (catalog.get('execution') or {}).get(channel) or {}
    blocked = sorted({str(v.get('reason_code')) for v in execution.values() if not v.get('can_submit')})
    view = {'image_engines': [[e, on, list(models)] for e, on, models in engines],
            'video_capabilities': len(caps), 'video_enabled': sum(1 for _, s in caps if s == 'enabled'),
            'video_fingerprint': hashlib.sha256(json.dumps(caps).encode()).hexdigest()[:12],
            'video_submittable': sum(1 for v in execution.values() if v.get('can_submit')), 'video_blocked_reasons': blocked,
            'video_catalog': {'state': catalog.get('state'), 'registry_state': catalog.get('registry_state'),
                              'conflicts': len([c for c in catalog.get('conflicts') or [] if channel in json.dumps(c)])}}
    if world_analysis is not None:
        view['world_analysis'] = world_analysis
    return view


def hub_baseline(env, app, helm):
    if not env.get('HUB_MCP_URL') or not env.get('HUB_MCP_BEARER_TOKEN'):
        return {'error': 'hub_not_configured'}
    try:
        record = hub_get(env, app)
    except Exception as exc:
        return {'error': f'hub_unavailable:{type(exc).__name__}'}
    app_info = record.get('app') or {}
    published_ver = app_info.get('publishedVersion')
    published = (find_version(record, published_ver) if published_ver else None) or {}
    digest = (published.get('chart') or {}).get('packageDigest')
    return {'publishedVersion': published_ver, 'groupId': app_info.get('groupId'),
            'packageDigest': digest, 'matchesHelm': bool(helm) and digest == helm.get('packageDigest')}


def navigation_baseline(studio):
    """Record user-visible routes, including other apps sharing the same sidebar."""
    status, value = studio.request('GET', '/studio/navigation')
    if status != 200 or not isinstance(value, dict):
        raise RuntimeError(f'Studio navigation read failed: HTTP {status}')
    projection = value['projection']
    scope = projection['scope']
    identity = [scope[key] for key in ('userId', 'organizationId', 'stationId')]
    routes = {}
    for entry in projection['entries']:
        parent = entry['appId'] + '/' + entry['entryId']
        routes[parent] = [entry['title'], entry['route'], entry['pinned']]
        for child in entry.get('children') or []:
            routes[parent + '/' + child['entryId']] = [child['title'], child['route']]
    return {'scope': hashlib.sha256(json.dumps(identity).encode()).hexdigest(),
            'mode': value['mode'], 'routes': routes}


def snapshot(env, app):
    studio = Studio(env)
    studio.login()
    cluster = studio.app_snapshot(app)
    helm = cluster.get('helm')
    hub_info = hub_baseline(env, app, helm)
    view = studio.view()
    consumer_services = {}
    for consumer in CONSUMER_APPS:
        try:
            consumer_services[consumer] = card_summary(pick_card(view, consumer))['service']
        except RuntimeError:
            consumer_services[consumer] = None
    resolved_category = cluster.get('category') or _snapshot_category(cluster)
    if resolved_category == 'channel' and app in ANALYSIS_CONSUMER_CHANNELS:
        try:
            consumer_services['world'] = card_summary(pick_card(view, 'world'))['service']
        except RuntimeError:
            pass
    if resolved_category == 'channel':
        mcp = studio_mcp(env)
        image_caps, _ = mcp.tool('image.capabilities')
        video_caps, _ = mcp.tool('video.capabilities')
        world_analysis = world_analysis_view(mcp) if app in ANALYSIS_CONSUMER_CHANNELS else None
        consumers = consumer_view(image_caps, video_caps, app, world_analysis=world_analysis)
    else:
        consumers = {'status': 'not_applicable', 'reason': 'non_channel_app'}
    studio_decl = (helm or {}).get('studio') or {}
    if resolved_category == 'system' or studio_decl.get('navigation'):
        try:
            navigation_info = navigation_app_summary(studio.navigation(), app)
        except Exception as exc:
            navigation_info = {'status': 'probe_unavailable', 'error': f'{type(exc).__name__}: {str(exc)[:160]}'}
    else:
        navigation_info = {'status': 'not_applicable', 'reason': 'non_navigation_app'}
    return {
        'schemaVersion': cluster.get('schemaVersion', 1),
        'app': cluster.get('app', app),
        'installationId': cluster.get('installationId'),
        'category': resolved_category,
        **({'navigationBaseline': navigation_baseline(studio)} if resolved_category == 'system' else {}),
        'namespace': cluster.get('namespace'),
        'workload': cluster.get('workload'),
        'replicas': cluster.get('replicas'),
        'deployment': cluster.get('deployment'),
        'takenAt': cluster.get('takenAt') or time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'hub': hub_info,
        'helm': helm,
        'pods': cluster.get('pods') or [],
        'workloadRefs': cluster.get('workloadRefs') or {'pvcs': [], 'secrets': []},
        'consumerServices': consumer_services,
        'activity': cluster.get('activity'),
        'registry': cluster.get('registry'),
        'studio': card_summary(pick_card(view, app)),
        'navigation': navigation_info,
        'consumers': consumers,
    }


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
    'in_flight_after', 'submitted_counts', 'registry_generation', 'registry_capability_entries',
    'video_submittable', 'world_analysis_models', 'mcp_tools_count', 'studio_service_state',
    'navigation_diagnostic', 'navigation_children_count',
)


def compare(before, after):
    category = _snapshot_category(after)
    pods_after = after.get('pods') or []
    pod = pods_after[0] if pods_after else {}
    act_b, act_a = before.get('activity') or {}, after.get('activity') or {}
    helm = after.get('helm') or {}
    reg_b, reg_a = before.get('registry') or {}, after.get('registry') or {}
    replicas_b = before.get('replicas')
    deployment = after.get('deployment') or {}
    replicas_a = after.get('replicas', deployment.get('replicas'))
    zero_replicas = type(replicas_a) is int and replicas_a == 0 and not pods_after
    # A rolling upgrade can return both the new and the old Pod, in either order.
    versions = {
        normalize_version((after.get('studio') or {}).get('installed')),
        normalize_version(helm.get('appVersion')),
    }
    versions.update(normalize_version(p.get('image')) for p in pods_after)
    if not pods_after or 'image' in deployment:
        versions.add(normalize_version(deployment.get('image')))
    versions_aligned = len(versions) == 1 and '' not in versions
    counts = (replicas_a, deployment.get('replicas'), deployment.get('readyReplicas'))
    counts_match = all(type(n) is int and n == len(pods_after) for n in counts if n is not None)
    if not counts_match:
        pod_ready = False
    elif pods_after:
        pod_ready = all(p.get('ready') is True for p in pods_after)
    else:
        pod_ready = None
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
        activities = (act_b, act_a)
        statuses = [_activity_status(a) for a in activities]
        counts = [a.get('submitted_count') if isinstance(a, dict) else None for a in activities]
        # Older snapshots omit installationId and scope. Compare those fields
        # when present on both sides, but never invent a missing baseline.
        if any(before.get(k) and after.get(k) and before[k] != after[k]
               for k in ('app', 'installationId')):
            history_kept = False
        elif any(s in ('probe_unavailable', 'error') for s in statuses):
            history_kept = False
        elif any(s in ('not_applicable', 'skipped') for s in statuses):
            history_kept = None
        else:
            history_kept = (
                all(s == 'ok' for s in statuses)
                and all(type(n) is int and n >= 0 for n in counts)
                and (not act_b.get('scope') or not act_a.get('scope') or act_b['scope'] == act_a['scope'])
                and counts[1] >= counts[0]
            )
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
            'submitted_counts': [n if type(n) is int and n >= 0 else None for n in counts],
            'in_flight_after': act_a.get('active_count') if isinstance(act_a, dict) else None,
            'consumers_unchanged': before.get('consumers') == after.get('consumers'),
        }
        wa_b = (before.get('consumers') or {}).get('world_analysis')
        wa_a = (after.get('consumers') or {}).get('world_analysis')
        if isinstance(wa_b, dict) or isinstance(wa_a, dict):
            wa_b = wa_b if isinstance(wa_b, dict) else {}
            wa_a = wa_a if isinstance(wa_a, dict) else {}
            if wa_a.get('status') != 'ok':
                wa_available = False
            elif wa_a.get('enabled'):
                wa_available = True
            elif wa_b.get('enabled'):
                wa_available = False
            else:
                wa_available = None
            result |= {
                'world_analysis_available': wa_available,
                'world_analysis_models': [wa_b.get('models'), wa_a.get('models')],
            }
        listeners_b = before.get('listeners') if 'listeners' in before else before.get('servicePorts')
        listeners_a = after.get('listeners') if 'listeners' in after else after.get('servicePorts')
        if listeners_b is not None and listeners_a is not None:
            result['listeners_unchanged'] = listeners_b == listeners_a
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
            'navigation_declared': bool(studio_decl.get('navigation')),
            'dashboard_declared': bool(studio_decl.get('dashboard')),
        }
        nav_b = before.get('navigation') if isinstance(before.get('navigation'), dict) else {}
        nav_a = after.get('navigation') if isinstance(after.get('navigation'), dict) else {}
        if nav_a.get('status') == 'probe_unavailable':
            result |= {
                'navigation_present': False,
                'navigation_healthy': False,
                'navigation_diagnostic': nav_a.get('error'),
            }
        elif nav_a.get('mode') == 'preinstalled':
            nav_present = bool(nav_a.get('present'))
            result |= {
                'navigation_present': nav_present,
                'navigation_version_aligned': (normalize_version(nav_a.get('appVersion')) == installed_ver) if (nav_present and installed_ver) else False,
                'navigation_healthy': nav_present and nav_a.get('diagnostic') is None,
                'navigation_diagnostic': nav_a.get('diagnostic'),
                'navigation_children_count': [
                    nav_b.get('childrenCount') if nav_b.get('mode') == 'preinstalled' else None,
                    nav_a.get('childrenCount'),
                ],
            }
            if nav_b.get('mode') == 'preinstalled' and nav_b.get('present') and (nav_b.get('childrenCount') or 0) > 0:
                result['navigation_children_kept'] = (nav_a.get('childrenCount') or 0) >= (nav_b.get('childrenCount') or 0)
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
    if category == 'system':
        old, new = before.get('navigationBaseline'), after.get('navigationBaseline')
        if not old or not new:
            result['navigation_preserved'] = None
            result['navigation_evidence'] = 'baseline_unavailable'
        elif (old['scope'], old['mode']) != (new['scope'], new['mode']):
            result['navigation_preserved'] = False
            result['navigation_evidence'] = 'scope_or_mode_changed'
        else:
            changes = {key: {'before': value, 'after': new['routes'].get(key)}
                       for key, value in old['routes'].items() if new['routes'].get(key) != value}
            result['navigation_preserved'] = not changes
            result['navigation_differences'] = changes
    return result


# ---------- CLI ----------

def _reject_legacy_snapshot_flags(argv):
    tokens = list(sys.argv[1:] if argv is None else argv)
    for token in tokens:
        flag = token.split('=', 1)[0]
        if flag in LEGACY_SNAPSHOT_FLAGS:
            raise SystemExit(f'unsupported legacy argument {flag}: 已切换为受控 Studio 只读快照接口，无需集群参数')


def _redact_error_text(message):
    text = str(message or '').strip()
    home = os.path.expanduser('~')
    for variant in {home, home.replace('\\', '/'), home.replace('/', '\\')}:
        if variant and len(variant) > 3:
            text = text.replace(variant, '%USERPROFILE%')
    return text[:400]


def _run_cli(args, env):
    if args.command == 'hub-list':
        value, _ = hub(env).tool('app_publish.list', {})
        items = value.get('apps') or value.get('items') or [] if isinstance(value, dict) else []
        print(json.dumps([{k: a.get(k) for k in ('appId', 'groupId', 'publishedVersion', 'enabled')} for a in items], ensure_ascii=False, indent=1))
    elif args.command == 'hub-orgs':
        value, _ = hub(env).tool('app_publish.organizations', {})
        print(json.dumps(value, ensure_ascii=False, indent=1))
    elif args.command == 'hub-get':
        record = hub_get(env, args.app)
        print(json.dumps(format_hub_get(args.app, record), ensure_ascii=False, indent=1))
    elif args.command == 'hub-readiness':
        value, _ = hub(env).tool('app_publish.readiness', {'app_id': args.app})
        print(json.dumps(value, ensure_ascii=False, indent=1))
    elif args.command == 'hub-studio-policy':
        return hub_studio_policy_command(env, args.app, args.put, args.apply)
    elif args.command == 'hub-publish':
        with open(args.listing, encoding='utf-8') as handle:
            listing = json.load(handle)
        payload = build_publish_payload(args.app, listing, args)
        if not args.apply:
            print(json.dumps({'dry_run': True, 'tool': 'app_publish.publish', 'arguments': payload}, ensure_ascii=False, indent=1))
            return 0
        value, is_err = hub(env).tool('app_publish.publish', payload)
        print(json.dumps(value, ensure_ascii=False, indent=1))
        return 1 if is_err else 0
    elif args.command == 'hub-grant':
        payload = {'appId': args.app, 'organizationIds': list(args.org)}
        if not args.apply:
            print(json.dumps({'dry_run': True, 'tool': 'app_publish.grant_organizations', 'arguments': payload}, ensure_ascii=False, indent=1))
            return 0
        value, is_err = hub(env).tool('app_publish.grant_organizations', payload)
        print(json.dumps(value, ensure_ascii=False, indent=1))
        return 1 if is_err else 0
    elif args.command == 'hub-enable':
        record = hub_get(env, args.app)
        payload = {'appId': args.app, 'expectedRevision': record['app']['revision'], 'reason': args.reason}
        if not args.apply:
            print(json.dumps({'dry_run': True, 'tool': 'app_publish.enable', 'arguments': payload}, ensure_ascii=False, indent=1))
            return 0
        value, is_err = hub(env).tool('app_publish.enable', payload)
        print(json.dumps(value, ensure_ascii=False, indent=1))
        return 1 if is_err else 0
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
            # Read back: a release that did not take effect must fail loudly, not print a stale version.
            published = None
            for attempt in range(3):
                published = (hub_get(env, args.app).get('app') or {}).get('publishedVersion')
                if published == args.version:
                    break
                time.sleep(5)
            print('published now', published)
            if published != args.version:
                print(f'hub-release did not take effect: Hub publishes {published}, expected {args.version}; '
                      'check hub-get and re-run hub-release', file=sys.stderr)
                return 2
    elif args.command == 'studio-view':
        studio = Studio(env); studio.login(); view = studio.view()
        apps = args.apps or [item['appId'] for item in view['items']]
        print(json.dumps({'partial': view.get('partial'), 'cards': {a: card_summary(pick_card(view, a)) for a in apps}}, ensure_ascii=False, indent=1))
    elif args.command == 'studio-nav':
        studio = Studio(env); studio.login(); nav = studio.navigation()
        out = format_studio_nav(nav, args.apps or None)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 1 if args.apps and out.get('missing') else 0
    elif args.command == 'studio-operation':
        studio = Studio(env); studio.login()
        status, operation = studio.request('GET', f'/api/operations/{args.operation_id}')
        print(json.dumps({'http': status, 'operation': operation}, ensure_ascii=False, indent=1))
        return 0 if status == 200 else 1
    elif args.command == 'studio-install':
        return studio_install(env, args.app, args.state_dir, args.apply, args.poll_seconds,
                              args.wait_candidate_seconds, args.new_operation, args.target_version, args.manifest_digest)
    elif args.command == 'studio-upgrade':
        return studio_upgrade(env, args.app, args.state_dir, args.apply, args.poll_seconds,
                              args.require_idle, args.wait_candidate_seconds, args.target_version, args.manifest_digest)
    elif args.command == 'snapshot':
        value = snapshot(env, args.app)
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


def main(argv=None):
    _reject_legacy_snapshot_flags(argv)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--env-file', help='load credentials from a dotenv file instead of the process environment')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('hub-list')
    sub.add_parser('hub-orgs')
    p = sub.add_parser('hub-get'); p.add_argument('app')
    p = sub.add_parser('hub-readiness'); p.add_argument('app')
    p = sub.add_parser('hub-studio-policy'); p.add_argument('app')
    p.add_argument('--put', help='JSON file with allowedGrants, allowedServices, allowedMcpTools, allowNavigation')
    p.add_argument('--apply', action='store_true')
    p = sub.add_parser('hub-publish'); p.add_argument('app')
    p.add_argument('--listing', required=True, help='JSON file with name, groupId, category, summary, description, developer, showcase')
    for name in ('--version', '--chart-version', '--manifest-digest', '--package-digest', '--source-revision'):
        p.add_argument(name, required=True)
    p.add_argument('--notes', required=True); p.add_argument('--publisher', default='VerdantFlare')
    p.add_argument('--source-url'); p.add_argument('--oci-base', default='oci://registry.verdantflare.ai/charts')
    p.add_argument('--upstream-version'); p.add_argument('--license-id'); p.add_argument('--license-url')
    p.add_argument('--org', action='append', required=True, help='organization ID to grant (repeatable)')
    p.add_argument('--expected-revision', type=int, default=0)
    p.add_argument('--apply', action='store_true')
    p = sub.add_parser('hub-grant'); p.add_argument('app')
    p.add_argument('--org', action='append', required=True, help='organization ID to grant (repeatable)')
    p.add_argument('--apply', action='store_true')
    p = sub.add_parser('hub-enable'); p.add_argument('app')
    p.add_argument('--reason', default='re-enable distribution')
    p.add_argument('--apply', action='store_true')
    p = sub.add_parser('hub-register'); p.add_argument('app')
    for name in ('--version', '--chart-version', '--manifest-digest', '--package-digest', '--source-revision'):
        p.add_argument(name, required=True)
    p.add_argument('--notes', required=True); p.add_argument('--publisher', default='VerdantFlare')
    p.add_argument('--source-url'); p.add_argument('--oci-base', default='oci://registry.verdantflare.ai/charts')
    p.add_argument('--request-id'); p.add_argument('--apply', action='store_true')
    p = sub.add_parser('hub-release'); p.add_argument('app'); p.add_argument('--version', required=True)
    p.add_argument('--request-id'); p.add_argument('--apply', action='store_true')
    p = sub.add_parser('studio-view'); p.add_argument('apps', nargs='*')
    p = sub.add_parser('studio-nav'); p.add_argument('apps', nargs='*')
    p = sub.add_parser('studio-operation'); p.add_argument('operation_id')
    p = sub.add_parser('studio-install'); p.add_argument('app'); p.add_argument('--state-dir', default='.tmp/app-update')
    p.add_argument('--target-version', help='required for a fresh --apply; exact app version')
    p.add_argument('--manifest-digest', help='pin the verified OCI manifest digest')
    p.add_argument('--poll-seconds', type=int, default=600); p.add_argument('--apply', action='store_true')
    p.add_argument('--new', action='store_true', dest='new_operation',
                   help='ignore any terminal state file and submit a fresh install operation')
    p.add_argument('--wait-candidate-seconds', type=int, default=0,
                   help='wait up to N seconds (0..300) when a newly released app card or install action is not yet visible')
    p = sub.add_parser('studio-upgrade'); p.add_argument('app'); p.add_argument('--state-dir', default='.tmp/app-update')
    p.add_argument('--target-version', help='required for a fresh --apply; exact app version')
    p.add_argument('--manifest-digest', help='pin the verified OCI manifest digest')
    p.add_argument('--poll-seconds', type=int, default=600); p.add_argument('--apply', action='store_true')
    p.add_argument('--require-idle', action='store_true', help='defer unless admission can be held and idle verified')
    p.add_argument('--wait-candidate-seconds', type=int, default=0,
                   help='wait up to N seconds (0..300) when a fresh upgrade sees NO_NEWER_CANDIDATE')
    p = sub.add_parser('snapshot'); p.add_argument('app'); p.add_argument('--out', required=True)
    p = sub.add_parser('compare'); p.add_argument('before'); p.add_argument('after')
    args = parser.parse_args(argv)
    env = dict(os.environ) | (load_env_file(args.env_file) if args.env_file else {})
    try:
        return _run_cli(args, env)
    except urllib.error.URLError as exc:
        reason = getattr(exc, 'reason', exc)
        print(json.dumps({
            'error': True,
            'code': 'NETWORK_UNAVAILABLE',
            'command': args.command,
            'cause': type(reason).__name__,
            'detail': _redact_error_text(reason),
        }, ensure_ascii=False, indent=1))
        return 1
    except (RuntimeError, ValueError, OSError) as exc:
        print(json.dumps({
            'error': True,
            'code': 'COMMAND_FAILED',
            'command': args.command,
            'cause': type(exc).__name__,
            'detail': _redact_error_text(exc),
        }, ensure_ascii=False, indent=1))
        return 1


if __name__ == '__main__':
    sys.exit(main())
