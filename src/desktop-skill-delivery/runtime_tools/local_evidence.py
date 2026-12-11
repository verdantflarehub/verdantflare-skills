"""Read installed WorkBuddy resources into the closed local-report format.

The caller obtains binding fields from its authenticated connection/batch.
This module verifies local bytes only: no publisher, server or host attestation,
network, file output, recovery, credentials, timestamps or success verdicts.
"""
from __future__ import annotations

import re
import uuid

import install_operation as operation
import install_transaction as tx
import config_transaction as cfg
import host_workbuddy as workbuddy

FIELDS = frozenset({'observation_id', 'connection_id', 'verification_id',
                    'connection_revision', 'authorization_epoch', 'device_id',
                    'host_product_id', 'scope_id', 'environment_ref', 'release_id',
                    'manifest_sha256', 'config_sha256'})


def _id(value):
    if type(value) is not str:
        return False
    try:
        parsed = uuid.UUID(value)
        return parsed.version == 7 and str(parsed) == value
    except ValueError:
        return False


def _match(pattern, value):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def binding(value):
    tx.require(type(value) is dict and set(value) == FIELDS, 'LOCAL_MATERIAL_BINDING_INVALID')
    value = dict(value)
    tx.require(all(_id(value[k]) for k in ('observation_id', 'connection_id', 'verification_id'))
               and all(type(value[k]) is int and 0 < value[k] < 2**63
                       for k in ('connection_revision', 'authorization_epoch'))
               and type(value['host_product_id']) is str and value['host_product_id'] == 'workbuddy'
               and type(value['scope_id']) is str
               and value['scope_id'] in ('workbuddy-b01-v1', 'workbuddy-b02-v1', 'workbuddy-b03-v1')
               and _match(r'[A-Za-z0-9_-]{1,128}', value['device_id'])
               and all(_match(r'[A-Za-z0-9._-]{1,128}', value[k])
                       for k in ('environment_ref', 'release_id'))
               and all(_match(r'[0-9a-f]{64}', value[k])
                       for k in ('manifest_sha256', 'config_sha256')),
               'LOCAL_MATERIAL_BINDING_INVALID')
    return value


def installed(manager, scope_key, value):
    value = binding(value)
    tx.require(type(scope_key) is str and scope_key in manager.scopes,
               'UNKNOWN_LIFECYCLE_SCOPE')
    engine = manager.scopes[scope_key]
    tx.require(type(engine) is operation.InstallOperation and engine._workbuddy_url is not None
               and engine.schema == operation.RUNTIME_SCHEMA,
               'LOCAL_MATERIAL_WORKBUDDY_REQUIRED')
    tx.require(engine._workbuddy_url.rsplit('/', 1)[-1] == value['connection_id'],
               'LOCAL_MATERIAL_CONNECTION_CHANGED')
    # Follow the existing lifecycle lock order. No constructors or recovery run
    # here, and no lock is reacquired by calling the public verification helpers.
    with manager._gate(), manager._resources():
        manager._idle()
        journal = engine._active()
        tx.require(journal is not None and journal['state'] == 'cleaned'
                   and journal['schema'] == operation.RUNTIME_SCHEMA,
                   'LOCAL_MATERIAL_COMMITTED_INSTALL_REQUIRED')
        ledgers = {}
        for kind in engine.kinds:
            resource = getattr(engine, kind)
            pending = engine._child_active(kind)
            terminal = cfg.TERMINAL if kind == 'config' else {'committed', 'recovered'}
            tx.require(pending is None or pending['state'] in terminal,
                       'LOCAL_MATERIAL_RECOVERY_REQUIRED')
            tx.require(pending is None or resource._compensation(pending).state() != 'requested',
                       'LOCAL_MATERIAL_COMPENSATION_REQUIRED')
            ledger, revision = resource.snapshot()
            result = journal[kind]['result']
            tx.require(type(result) is dict and result.get('revision') == revision,
                       'LOCAL_MATERIAL_LEDGER_CHANGED')
            if kind != 'config':
                resource._check_tree(ledger)
            ledgers[kind] = ledger
        tx.require(ledgers['skills']['files'] and ledgers['skills']['release'] == value['release_id'],
                   'LOCAL_MATERIAL_RELEASE_CHANGED')
        pointer_raw = tx.read(engine.runtime.root / 'runtime.json')
        tx.require(pointer_raw is not None, 'LOCAL_MATERIAL_RUNTIME_MISSING')
        pointer = tx.decode(pointer_raw)
        tx.require(type(pointer) is dict and set(pointer) == {'schema', 'tree_sha256', 'release'}
                   and pointer['schema'] == 'vf.runtime-pointer/v1'
                   and pointer['tree_sha256'] == journal['runtime']['tree'],
                   'LOCAL_MATERIAL_RUNTIME_CHANGED')
        manifest = manager.store._verify(pointer['tree_sha256'])
        tx.require(manifest['release'] == pointer['release'], 'LOCAL_MATERIAL_RUNTIME_CHANGED')
        raw, record = engine.config._file()
        tx.require(raw is not None and record['sha256'] == value['config_sha256'],
                   'LOCAL_MATERIAL_CONFIG_CHANGED')
        owned = engine.config._owned_bytes(raw)
        tx.require(owned is not None and tx.sha(owned) == ledgers['config']['owned_sha256'],
                   'LOCAL_MATERIAL_CONFIG_CHANGED')
        workbuddy.validate_desired(tx.decode(owned), admitted_url=engine._workbuddy_url)
        return tx.encode({'schema_version': 1, 'kind': 'installed', **value})
