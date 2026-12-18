import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
import uuid
from unittest.mock import AsyncMock, patch

from verdantflare_agent_codex.engine import Engine
from verdantflare_agent_codex.errors import BridgeError
from verdantflare_agent_codex.panel import create_panel_session
from verdantflare_agent_codex.recovery import panel_turn_id
from verdantflare_agent_codex.store import Store, canonical


def _write_vscdb(path: Path, mode: str) -> str:
    atoms = {
        'permission-selection-by-host-id:local': {'kind': 'agent-mode', 'agentMode': mode},
        'agent-mode-by-host-id': {'local': mode},
    }
    with closing(sqlite3.connect(path)) as conn:
        conn.execute('CREATE TABLE ItemTable(key TEXT PRIMARY KEY, value TEXT)')
        conn.execute('INSERT INTO ItemTable VALUES (?, ?)',
                     ('openai.chatgpt', json.dumps({'persisted-atom-state': atoms})))
        conn.commit()
    return str(path)


class PanelRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_native_user_message_marker_can_identify_a_turn(self):
        with tempfile.TemporaryDirectory() as cwd:
            task = {'cwd': canonical(cwd), 'thread_id': 'th'}
            thread = {'thread': {'id': 'th', 'cwd': cwd}}
            first = {'id': 'old', 'items': [{'type': 'agentMessage', 'clientId': 'expected'}]}
            second = {'id': 'correct', 'items': [{'type': 'userMessage', 'clientId': 'expected'}]}
            app = AsyncMock()
            app.call.side_effect = [
                thread, {'data': [first], 'nextCursor': 'page2'}, {'data': [second], 'nextCursor': None}]
            self.assertEqual('correct', await panel_turn_id(app, task, 'expected'))
            for other in ([], [second, dict(second, id='collision')]):
                app.call.side_effect = [thread, {'data': other, 'nextCursor': None}]
                with self.assertRaises(BridgeError) as caught:
                    await panel_turn_id(app, task, 'expected')
                self.assertEqual('RECOVERY_UNCONFIRMED', caught.exception.code)

    async def test_create_panel_session_propagates_host_full_access_to_thread_start(self):
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            db_path = _write_vscdb(root / 'state.vscdb', 'full-access')
            store = Store(str(root / 'tasks.db'))
            socket_path = str(root / 'panel.sock')
            created_tid = str(uuid.uuid4())
            calls = []

            class FakePanelConn:
                def __init__(self, *args):
                    self.process = None
                async def start(self):
                    return self
                async def close(self):
                    pass
                async def loaded(self):
                    return {created_tid}
                async def call(self, method, params):
                    calls.append((method, dict(params)))
                    if method == 'thread/start':
                        return {
                            'thread': {'id': created_tid, 'cwd': str(root)},
                            'approvalPolicy': params.get('approvalPolicy', 'on-request'),
                            'approvalsReviewer': params.get('approvalsReviewer', 'user'),
                            'sandbox': {'type': 'dangerFullAccess'
                                        if params.get('permissions') == ':danger-full-access'
                                        else 'workspaceWrite'},
                            'activePermissionProfile': {
                                'id': params.get('permissions', ':workspace'), 'extends': None},
                        }
                    if method == 'thread/name/set':
                        return {}
                    raise AssertionError(method)

            async def fake_inspect(sock, cwd):
                self.assertEqual(socket_path, sock)
                return db_path

            async def fake_open(sock, cwd, tid, *, inspect_only=False):
                return {'opened': True, 'thread_id': tid, 'permission_database': db_path}

            cfg = {'client': str(root / 'PanelTransport.exe'),
                   'hosts': [{'cwd': str(root), 'socket': socket_path}]}
            with (patch('verdantflare_agent_codex.panel.PanelConnection', FakePanelConn),
                  patch('verdantflare_agent_codex.panel.inspect_panel_host', fake_inspect),
                  patch('verdantflare_agent_codex.panel.open_panel_tab', fake_open)):
                res = await create_panel_session(cfg, store, {
                    'cwd': canonical(str(root)), 'request_id': 'req-1', 'name': 'Full Access Session'})
            self.assertEqual(created_tid, res['thread_id'])
            self.assertTrue(res['opened'])
            start_method, start_params = calls[0]
            self.assertEqual('thread/start', start_method)
            self.assertEqual(':danger-full-access', start_params['permissions'])
            self.assertEqual('never', start_params['approvalPolicy'])
            self.assertEqual('user', start_params['approvalsReviewer'])

    async def test_panel_queue_full_access_handles_zero_turn_and_null_profile_and_blocks_tightened_history(self):
        with (tempfile.TemporaryDirectory() as root_dir,
              patch.dict(os.environ, {'VERDANTFLARE_AGENT_CODEX_DEPTH': ''})):
            root = Path(root_dir)
            db_path = _write_vscdb(root / 'state.vscdb', 'full-access')
            socket_path = str(root / 'panel.sock')
            (root / 'panel.sock').write_text('', encoding='utf-8')
            scenario = {'resume_profile': {'id': ':workspace', 'extends': None},
                        'resume_sandbox': {'type': 'workspaceWrite'},
                        'resume_approval': 'on-request',
                        'has_turns': False}
            turn_starts = []

            class FakePanelConn:
                def __init__(self, *args):
                    self.process = None
                async def start(self):
                    return self
                async def close(self):
                    pass
                async def call(self, method, params):
                    if method == 'thread/resume':
                        return {
                            'thread': {'id': params['threadId'], 'cwd': str(root)},
                            'approvalPolicy': scenario['resume_approval'],
                            'approvalsReviewer': 'user',
                            'sandbox': dict(scenario['resume_sandbox']),
                            'activePermissionProfile': scenario['resume_profile'],
                            'turnsBackwardsCursor': 'cur-1' if scenario['has_turns'] else None,
                        }
                    if method == 'thread/turns/list':
                        turns = [{'id': 'old-turn', 'status': 'completed', 'items': []}] if scenario['has_turns'] else []
                        turns.extend({'id': f'turn-{i + 1}', 'status': 'completed', 'items': []} for i in range(len(turn_starts)))
                        return {'data': turns, 'nextCursor': None}
                    if method == 'turn/start':
                        if scenario.get('reject_turn_start'):
                            raise BridgeError('BACKEND_ERROR', 'Backend rejected the request',
                                              details={'method': 'turn/start', 'backend_error_code': -32600})
                        turn_starts.append(dict(params))
                        return {'turn': {'id': f'turn-{len(turn_starts)}'}}
                    raise AssertionError(method)

            class FakeProbePlugin:
                def __init__(self, *args):
                    pass
                async def effective_turn_permissions(self, thread_id, turn_id, cwd):
                    return {
                        'permissions': ':danger-full-access',
                        'approvalPolicy': 'never',
                        'approvalsReviewer': 'user',
                        'sandboxPolicy': {'type': 'dangerFullAccess'},
                    }

            async def fake_connect_panel(cfg, task):
                return FakePanelConn(), {'cwd': str(root), 'socket': socket_path}

            async def fake_open_tab(sock, cwd, tid, *, inspect_only=False):
                return {'opened': True, 'thread_id': tid, 'permission_database': db_path}

            async def fake_read_native_result(conn, native, task, captured):
                return ('completed', {'answer': 'ok', 'commands': [], 'files': [], 'unresolved': []},
                        {'sandboxPolicy': {'type': 'dangerFullAccess'}, 'approvalPolicy': 'never',
                         'approvalsReviewer': 'user'})

            engine = Engine({
                'database': str(root / 'engine.db'),
                'node': 'fake', 'extension': 'fake', 'codex': 'fake',
                'allowed_roots': [str(root)],
                'panel_transport': {'client': str(root / 'PanelTransport.exe'),
                                    'hosts': [{'cwd': str(root), 'socket': socket_path}]},
            })
            with (patch('verdantflare_agent_codex.engine.connect_panel', fake_connect_panel),
                  patch('verdantflare_agent_codex.engine.open_panel_tab', fake_open_tab),
                  patch('verdantflare_agent_codex.engine.Plugin', FakeProbePlugin),
                  patch('verdantflare_agent_codex.engine.read_native_result', fake_read_native_result)):
                await engine.start()
                try:
                    async def wait_terminal(tid):
                        for _ in range(100):
                            t = engine.store.task(tid)
                            if t['state'] in ('completed', 'failed', 'interrupted_unknown'):
                                return t
                            await asyncio.sleep(.02)
                        self.fail('Task did not finish')

                    # 1) Brand-new 0-turn thread with default :workspace upgrades to genuine full-access
                    t1 = await engine.call('codex_task_start', {
                        'request_id': 'r-zero-turn', 'mode': 'plugin',
                        'cwd': str(root), 'thread_id': 'th-zero', 'prompt': 'run full access',
                    })
                    done1 = await wait_terminal(t1['task_id'])
                    self.assertEqual('completed', done1['state'])
                    self.assertEqual('full-access', engine.store.submission(done1['id'])['permission_mode'])
                    # Codex 26.1215+ rejects turn/start.permissions without experimentalApi.
                    self.assertNotIn('permissions', turn_starts[0])
                    self.assertEqual({'type': 'dangerFullAccess'}, turn_starts[0]['sandboxPolicy'])
                    self.assertEqual('never', turn_starts[0]['approvalPolicy'])

                    # 2) Thread after native UI full-access turn (activePermissionProfile is None) succeeds
                    scenario.update(resume_profile=None,
                                    resume_sandbox={'type': 'dangerFullAccess'},
                                    resume_approval='never',
                                    has_turns=True)
                    t2 = await engine.call('codex_task_start', {
                        'request_id': 'r-null-profile', 'mode': 'plugin',
                        'cwd': str(root), 'thread_id': 'th-ui-full', 'prompt': 'continue full access',
                    })
                    done2 = await wait_terminal(t2['task_id'])
                    self.assertEqual('completed', done2['state'])
                    self.assertEqual('full-access', engine.store.submission(done2['id'])['permission_mode'])
                    self.assertEqual(2, len(turn_starts))

                    # 3) Existing thread with prior turns tightened to :workspace fails closed with PERMISSIONS_CONFLICT
                    scenario.update(resume_profile={'id': ':workspace', 'extends': None},
                                    resume_sandbox={'type': 'workspaceWrite'},
                                    resume_approval='on-request',
                                    has_turns=True)
                    t3 = await engine.call('codex_task_start', {
                        'request_id': 'r-conflict', 'mode': 'plugin',
                        'cwd': str(root), 'thread_id': 'th-tightened', 'prompt': 'must not downgrade or escalate',
                    })
                    done3 = await wait_terminal(t3['task_id'])
                    self.assertEqual('failed', done3['state'])
                    err3 = json.loads(done3['error']) if isinstance(done3['error'], str) else done3['error']
                    self.assertEqual('PERMISSIONS_CONFLICT', err3['code'])
                    self.assertEqual(2, len(turn_starts))

                    # 4) Explicit backend rejection of turn/start creates no turn: fail, not unknown
                    scenario.update(resume_profile=None,
                                    resume_sandbox={'type': 'dangerFullAccess'},
                                    resume_approval='never',
                                    has_turns=True, reject_turn_start=True)
                    t4 = await engine.call('codex_task_start', {
                        'request_id': 'r-rejected', 'mode': 'plugin',
                        'cwd': str(root), 'thread_id': 'th-rejected', 'prompt': 'backend rejects',
                    })
                    done4 = await wait_terminal(t4['task_id'])
                    self.assertEqual('failed', done4['state'])
                    err4 = json.loads(done4['error']) if isinstance(done4['error'], str) else done4['error']
                    self.assertEqual('BACKEND_ERROR', err4['code'])
                    self.assertEqual(2, len(turn_starts))

                    # 5) codex_task_continue routes via panel_transport when plugin IPC pipe is missing
                    scenario.update(resume_profile=None,
                                    resume_sandbox={'type': 'dangerFullAccess'},
                                    resume_approval='never',
                                    has_turns=True, reject_turn_start=False)
                    c1 = await engine.call('codex_task_continue', {
                        'request_id': 'r-continue-panel-1',
                        'task_id': t1['task_id'],
                        'expected_turn_id': done1['turn_id'],
                        'prompt': 'follow-up turn via panel transport',
                    })
                    self.assertEqual(t1['task_id'], c1['task_id'])
                    done_c1 = await wait_terminal(t1['task_id'])
                    self.assertEqual('completed', done_c1['state'])
                    self.assertEqual('turn-3', done_c1['turn_id'])
                    self.assertNotEqual(done1['turn_id'], done_c1['turn_id'])
                    res_turn1 = await engine.call('codex_task_result', {'task_id': t1['task_id'], 'turn_id': done1['turn_id']})
                    res_turn3 = await engine.call('codex_task_result', {'task_id': t1['task_id'], 'turn_id': done_c1['turn_id']})
                    self.assertTrue(res_turn1['ready'])
                    self.assertTrue(res_turn3['ready'])
                finally:
                    await engine.close()

