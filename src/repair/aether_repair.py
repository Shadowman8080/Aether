#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Aether Repair: automatic integrity checks, safe self-repair and system restore.

The checker is read-only. When it finds a problem, the local on-device AI model
is asked to choose from a small catalog of fixed repair or restore actions. The
model reply is untrusted input: it is parsed, checked against the detected
issues and the catalog, and limited to allowlisted files, restore points, units
and fixed argv lists. No model text is ever passed to a shell. A rule-based
plan runs when the model is unavailable or its reply is rejected, and as a
safety net for anything the model missed. Restore points hold verified copies
of critical files captured from an earlier working system.
"""
from __future__ import annotations

import argparse
import configparser
import hashlib
import json
import os
import posixpath
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

SCHEMA = 1
ID = re.compile(r'[a-z][a-z0-9_]{0,40}\Z')
SHA256 = re.compile(r'[0-9a-f]{64}\Z')
KERNEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,63}\Z')
UNIT = re.compile(r'[A-Za-z0-9_.@-]+\.(?:service|socket|timer|target|path|mount|slice)\Z')
PATH_PREFIXES = ('/etc/', '/usr/bin/', '/usr/sbin/', '/usr/lib/', '/usr/libexec/',
                 '/usr/share/xsessions/', '/usr/share/wayland-sessions/', '/usr/share/xgreeters/')
FILE_ISSUES = ('missing_file', 'modified_file', 'invalid_config')
SERVICE_ISSUES = ('failed_unit', 'service_inactive')
RESTARTABLE_UNITS = ('lightdm.service', 'NetworkManager.service', 'systemd-resolved.service')
REQUIRED_UNITS = ('lightdm.service',)
OWN_UNITS = ('aether-repair.service', 'aether-repair-ai.service',
             'aether-repair.timer', 'aether-repair-ai.socket')
MAX_ACTIONS = 6
MAX_ISSUES_IN_PROMPT = 16
COOLDOWN_SECONDS = 600
DEFAULT_TIMEOUT = 480
MAX_AI_REPLY = 8000
POINT_ID = re.compile(r'[0-9]{8}T[0-9]{12}-[0-9a-f]{8}\Z')
CREATED = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z')
RESTORE_SCHEMA = 1
RESTORE_REASONS = ('manual', 'healthy', 'before-repair', 'after-repair', 'before-restore', 'after-restore')
AUTO_RESTORE_REASONS = ('healthy', 'before-repair', 'after-repair', 'before-restore', 'after-restore')
KEEP_AUTO_POINTS = 5
MAX_RESTORE_POINTS_IN_REPORT = 8
MAX_POINT_FILES = 256
MAX_POINT_MANIFEST = 512 * 1024
MAX_RESTORE_BYTES = 512 * 1024 * 1024
MIN_RESTORE_FREE_BYTES = 16 * 1024 * 1024

SYSTEM_PROMPT = (
    'You are Aether Repair, the local repair planner for Aether Linux. '
    'You receive a JSON health report and allowed_actions. '
    'Reply with a JSON object: a short diagnosis and an actions list. '
    'Choose only actions listed in allowed_actions that fix a reported issue. '
    'restore_file restores the named reported file. '
    'restart_service restarts the named reported failed or inactive service. '
    'enable_display_manager restores the display-manager.service alias for lightdm.service. '
    'finish_package_setup finishes interrupted package setup. '
    'rebuild_initramfs rebuilds a missing initramfs. '
    'Do not restart a service for a file or display_manager_link issue. '
    'Use an empty actions list when nothing fits. '
    'Example: issues [{"code":"missing_file","file":"lightdm_conf"},'
    '{"code":"display_manager_link"}] -> '
    '{"diagnosis":"The LightDM configuration is missing and the display-manager alias is broken.",'
    '"actions":[{"action":"restore_file","file":"lightdm_conf"},'
    '{"action":"enable_display_manager"}]}'
)

RESTORE_SYSTEM_PROMPT = (
    'You are Aether Restore, the local restore planner for Aether Linux. '
    'You receive a JSON health report, restore_points and allowed_actions. '
    'Reply with a JSON object: a short diagnosis and an actions list. '
    'Choose only actions listed in allowed_actions that fix a reported issue. '
    'restore_point restores system files from a verified restore point named in restore_points. '
    'restore_file restores the named reported file from the pristine store. '
    'restart_service restarts the named reported failed or inactive service. '
    'enable_display_manager restores the display-manager.service alias for lightdm.service. '
    'finish_package_setup finishes interrupted package setup. '
    'rebuild_initramfs rebuilds a missing initramfs. '
    'Prefer restore_point when a listed restore point is healthy and matches the damage. '
    'Do not restart a service for a file or display_manager_link issue. '
    'Use an empty actions list when nothing fits. '
    'Example: issues [{"code":"modified_file","file":"kwinrc"}], '
    'restore_points [{"id":"20261231T120000123456-1a2b3c4d","healthy":true}] -> '
    '{"diagnosis":"A healthy restore point predates the damaged configuration.",'
    '"actions":[{"action":"restore_point","point":"20261231T120000123456-1a2b3c4d"}]}'
)


class RepairError(RuntimeError):
    """A repair operation could not continue."""


class AIUnavailable(RuntimeError):
    """The local AI planner or its inference engine is not available."""


def share_dir():
    return Path(os.environ.get('AETHER_REPAIR_SHARE', '/usr/share/aether-repair'))


def state_dir():
    return Path(os.environ.get('AETHER_REPAIR_STATE', '/var/lib/aether/repair'))


def restore_state_dir():
    return Path(os.environ.get('AETHER_REPAIR_RESTORE_STATE', '/var/lib/aether/restore'))


def ai_socket():
    return Path(os.environ.get('AETHER_REPAIR_AI_SOCKET', '/run/aether-repair/ai.sock'))


def disabled_path():
    return Path(os.environ.get('AETHER_REPAIR_DISABLED', '/etc/aether-repair-disabled'))


def system_root():
    return Path(os.environ.get('AETHER_REPAIR_ROOT', '/'))


def utcnow():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def sanitize_text(value, limit=400):
    if value is None:
        return ''
    text = ''.join(ch if ch.isprintable() or ch in ' \t' else ' ' for ch in str(value))
    return ' '.join(text.split())[:limit]


def atomic_bytes(path, data, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    fd, name = tempfile.mkstemp(prefix='.' + path.name + '.', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
        try:
            parent = os.open(str(path.parent), os.O_DIRECTORY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        except OSError:
            pass
    finally:
        if os.path.exists(name):
            os.unlink(name)


def atomic_json(path, value, mode=0o644):
    atomic_bytes(path, (json.dumps(value, indent=2, sort_keys=True) + '\n').encode('utf-8'), mode)


def normalized_system_path(value):
    if not isinstance(value, str) or not value.startswith('/') or '\x00' in value:
        raise ValueError('path must be absolute')
    if posixpath.normpath(value) != value:
        raise ValueError('path must be normalized')
    if not value.startswith(PATH_PREFIXES):
        raise ValueError('path is outside the protected system locations')
    return value


def load_baseline(share=None):
    share = Path(share) if share else share_dir()
    path = share / 'baseline.json'
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise RepairError('repair baseline is unavailable: ' + type(exc).__name__) from None
    if not isinstance(value, dict) or value.get('schema') != SCHEMA or not isinstance(value.get('files'), list):
        raise RepairError('repair baseline has an unsupported format')
    entries = []
    by_id = {}
    for raw in value['files']:
        if not isinstance(raw, dict):
            raise RepairError('repair baseline entry is invalid')
        identifier = raw.get('id')
        if not isinstance(identifier, str) or not ID.fullmatch(identifier) or identifier in by_id:
            raise RepairError('repair baseline has an invalid or duplicate file id')
        try:
            entry = {
                'id': identifier,
                'path': normalized_system_path(raw.get('path')),
                'sha256': raw.get('sha256') if isinstance(raw.get('sha256'), str) else '',
                'size': raw.get('size') if isinstance(raw.get('size'), int) and raw['size'] >= 0 else -1,
                'mode': raw.get('mode') if isinstance(raw.get('mode'), int) and 0 <= raw['mode'] <= 0o777 else 0o644,
                'restore': raw.get('restore') is True,
            }
        except ValueError as exc:
            raise RepairError('repair baseline entry is invalid: ' + str(exc)) from None
        if not SHA256.fullmatch(entry['sha256']) or entry['size'] < 0:
            raise RepairError('repair baseline entry has invalid digest metadata')
        link = raw.get('link')
        if link is not None:
            if not isinstance(link, dict):
                raise RepairError('repair baseline symlink data is invalid')
            try:
                link_path = normalized_system_path(link.get('path'))
            except ValueError as exc:
                raise RepairError('repair baseline symlink path is invalid: ' + str(exc)) from None
            target = link.get('target')
            if not isinstance(target, str) or not target or len(target) > 200 or '\x00' in target:
                raise RepairError('repair baseline symlink target is invalid')
            entry['link'] = {'path': link_path, 'target': target}
        entries.append(entry)
        by_id[identifier] = entry
    if not entries:
        raise RepairError('repair baseline is empty')
    return {'schema': SCHEMA, 'files': entries, 'by_id': by_id}


def _lightdm_conf_error(text):
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        parser.read_string(text)
    except configparser.Error:
        return 'configuration does not parse'
    if not parser.has_section('Seat:*'):
        return 'missing [Seat:*] section'
    for key in ('greeter-session', 'session-wrapper'):
        if not parser.get('Seat:*', key, fallback='').strip():
            return 'missing ' + key
    return None


def _lightdm_session_error(text):
    for line in text.splitlines():
        key, separator, value = line.partition('=')
        if separator and key.strip() == 'user-session' and value.strip():
            return None
    return 'missing user-session setting'


CONFIG_VALIDATORS = {
    'lightdm_conf': _lightdm_conf_error,
    'lightdm_session': _lightdm_session_error,
}


def detect_live(root=Path('/')):
    root = Path(root)
    try:
        mounts = (root / 'proc/mounts').read_text(encoding='utf-8', errors='replace')
        if any(line.split()[:2] == ['overlay', '/'] for line in mounts.splitlines() if line.split()):
            return True
    except OSError:
        pass
    return (root / 'run/aether-live').exists()


def _run(runner, argv, timeout=30, env=None):
    try:
        return runner(argv, capture_output=True, text=True, timeout=timeout, check=False, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _systemctl(runner, args, timeout=15):
    result = _run(runner, ['/usr/bin/systemctl', *args], timeout=timeout)
    if result is None:
        return None
    stderr = (result.stderr or '').lower()
    if result.returncode != 0 and ('not been booted with systemd' in stderr or 'system has not been booted' in stderr):
        return None
    return result


def _add_issue(issues, seen, issue):
    key = issue.get('file') or (issue.get('code'), issue.get('unit'), issue.get('kernel'))
    if key in seen:
        return
    seen.add(key)
    issues.append(issue)


def _probe_path(path):
    """Return 'present', 'missing' or 'unreadable' for a path without opening it."""
    try:
        os.lstat(path)
        return 'present'
    except (FileNotFoundError, NotADirectoryError):
        return 'missing'
    except OSError:
        return 'unreadable'


def repairable_issue(issue, restorable, root):
    """Return True only when the repair catalog has an action for this issue."""
    code = issue.get('code')
    if code in FILE_ISSUES:
        return issue.get('file') in restorable
    if code in SERVICE_ISSUES:
        return issue.get('unit') in RESTARTABLE_UNITS
    if code in ('display_manager_link', 'package_audit'):
        return True
    if code == 'missing_initramfs':
        return (Path(root) / 'usr/bin/aether-mkinitramfs').is_file()
    return False


def collect_issues(root=None, share=None, baseline=None, runner=subprocess.run, offline=False):
    """Collect allowlisted integrity issues. Read-only; no user files or logs."""
    root = Path(root) if root else system_root()
    share = Path(share) if share else share_dir()
    baseline = baseline or load_baseline(share)
    issues = []
    seen = set()
    live = detect_live(root)

    for entry in baseline['files']:
        target = root / entry['path'].lstrip('/')
        link = entry.get('link')
        file_problem = None
        unreadable = False
        if link:
            link_path = root / link['path'].lstrip('/')
            state = _probe_path(link_path)
            if state == 'unreadable':
                unreadable = True
            elif state == 'missing':
                file_problem = ('missing_file', 'symlink is missing')
            elif not os.path.islink(link_path):
                file_problem = ('modified_file', 'symlink target changed')
            else:
                try:
                    if os.readlink(link_path) != link['target']:
                        file_problem = ('modified_file', 'symlink target changed')
                except OSError:
                    unreadable = True
        if not file_problem and not unreadable:
            state = _probe_path(target)
            if state == 'unreadable':
                unreadable = True
            elif state == 'missing':
                file_problem = ('missing_file', 'file is missing')
            elif os.path.islink(target) or not target.is_file():
                file_problem = ('modified_file', 'file is not a regular file')
            else:
                try:
                    size = target.stat().st_size
                    if size != entry['size']:
                        file_problem = ('modified_file', 'file size changed')
                    elif sha256_file(target) != entry['sha256']:
                        file_problem = ('modified_file', 'file digest changed')
                except PermissionError:
                    unreadable = True
                except OSError:
                    file_problem = ('modified_file', 'file cannot be read')
        if unreadable:
            # A non-root check cannot look inside root-only directories or
            # read root-only files. Skip them instead of reporting false damage.
            continue
        if file_problem:
            code, detail = file_problem
            _add_issue(issues, seen, {'code': code, 'severity': 'high', 'file': entry['id'],
                                      'path': entry['path'], 'detail': detail})
            continue
        validator = CONFIG_VALIDATORS.get(entry['id'])
        if validator:
            try:
                with open(target, 'r', encoding='utf-8', errors='replace') as stream:
                    text = stream.read(65536)
            except OSError:
                continue
            error = validator(text)
            if error:
                _add_issue(issues, seen, {'code': 'invalid_config', 'severity': 'high',
                                          'file': entry['id'], 'path': entry['path'], 'detail': error})

    link_path = root / 'etc/systemd/system/display-manager.service'
    link_ok = False
    if os.path.islink(link_path):
        raw = os.readlink(link_path)
        resolved = posixpath.normpath(posixpath.join('/etc/systemd/system', raw)) if not raw.startswith('/') else posixpath.normpath(raw)
        if resolved in ('/usr/lib/systemd/system/lightdm.service', '/etc/systemd/system/lightdm.service'):
            link_ok = (root / resolved.lstrip('/')).is_file()
    if not link_ok:
        _add_issue(issues, seen, {'code': 'display_manager_link', 'severity': 'high',
                                  'path': '/etc/systemd/system/display-manager.service',
                                  'detail': 'display-manager alias is missing or does not point to lightdm.service'})

    if not offline:
        failed = _systemctl(runner, ['--failed', '--no-legend', '--no-pager', '--plain'], timeout=20)
        failed_names = []
        if failed is not None:
            for line in (failed.stdout or '').splitlines():
                parts = line.split()
                if parts and UNIT.fullmatch(parts[0]) and parts[0] not in OWN_UNITS:
                    failed_names.append(parts[0])
                    _add_issue(issues, seen, {'code': 'failed_unit', 'severity': 'high',
                                              'unit': parts[0], 'detail': 'systemd unit is failed'})
        state = _systemctl(runner, ['is-active', 'lightdm.service'], timeout=15)
        if state is not None and 'lightdm.service' not in failed_names:
            active = (state.stdout or '').strip()
            if active not in ('active', 'activating', 'reloading', 'refreshing'):
                _add_issue(issues, seen, {'code': 'service_inactive', 'severity': 'high',
                                          'unit': 'lightdm.service',
                                          'detail': 'lightdm service state is ' + sanitize_text(active or 'inactive', 30)})

        dpkg = root / 'usr/bin/dpkg'
        if dpkg.is_file() and (root / 'var/lib/dpkg/status').is_file():
            audit = _run(runner, [str(dpkg), '--audit'], timeout=30)
            if audit is not None and (audit.stdout or '').strip():
                _add_issue(issues, seen, {'code': 'package_audit', 'severity': 'medium',
                                          'detail': 'dpkg --audit reports unfinished package work'})

    if not live:
        boot = root / 'boot'
        if boot.is_dir():
            for kernel_file in sorted(boot.glob('vmlinuz-*')):
                version = kernel_file.name[len('vmlinuz-'):]
                if not KERNEL.fullmatch(version):
                    continue
                if not (boot / ('initramfs-' + version + '.img')).is_file():
                    _add_issue(issues, seen, {'code': 'missing_initramfs', 'severity': 'high',
                                              'kernel': version,
                                              'detail': 'initramfs is missing for kernel ' + version})
    restorable = set(restorable_ids(baseline))
    return [issue for issue in issues if repairable_issue(issue, restorable, root)]


def restorable_ids(baseline):
    return [entry['id'] for entry in baseline['files'] if entry['restore']]


def restore_point_ids(report):
    """Return valid restore point ids listed in the report, in listed order."""
    ids = []
    for item in report.get('restore_points', []) if isinstance(report, dict) else []:
        if isinstance(item, dict):
            point_id = item.get('id')
            if isinstance(point_id, str) and POINT_ID.fullmatch(point_id) and point_id not in ids:
                ids.append(point_id)
    return ids


def report_has_file_issue(report):
    return any(isinstance(issue, dict) and issue.get('code') in FILE_ISSUES
               for issue in report.get('issues', [])) if isinstance(report, dict) else False


def prompt_catalog(report, baseline):
    """Build a small catalog that only lists actions and values that fit this report."""
    issues = [issue for issue in report.get('issues', []) if isinstance(issue, dict)]
    codes = {issue.get('code') for issue in issues}
    restorable = set(restorable_ids(baseline))
    files = []
    for issue in issues:
        identifier = issue.get('file')
        if issue.get('code') in FILE_ISSUES and identifier in restorable and identifier not in files:
            files.append(identifier)
    units = []
    for issue in issues:
        unit = issue.get('unit')
        if issue.get('code') in SERVICE_ISSUES and unit in RESTARTABLE_UNITS and unit not in units:
            units.append(unit)
    points = restore_point_ids(report) if report_has_file_issue(report) else []
    catalog = []
    if points:
        catalog.append({'action': 'restore_point', 'fields': {'point': points},
                        'description': 'Restore system files from a verified restore point.'})
    if files:
        catalog.append({'action': 'restore_file', 'fields': {'file': files},
                        'description': 'Restore a reported system file from the pristine store.'})
    if units:
        catalog.append({'action': 'restart_service', 'fields': {'unit': units},
                        'description': 'Restart a reported failed or inactive service.'})
    if 'display_manager_link' in codes:
        catalog.append({'action': 'enable_display_manager',
                        'description': 'Restore the display-manager alias for lightdm.service.'})
    if 'package_audit' in codes:
        catalog.append({'action': 'finish_package_setup',
                        'description': 'Run dpkg --configure -a to finish package setup.'})
    if 'missing_initramfs' in codes:
        catalog.append({'action': 'rebuild_initramfs',
                        'description': 'Rebuild the missing initramfs for the kernel.'})
    return catalog


def response_schema(report, baseline):
    """Constrain model decoding to catalog actions and values that fit this report."""
    variants = []
    for item in prompt_catalog(report, baseline):
        action = item['action']
        properties = {'action': {'enum': [action]}}
        required = ['action']
        if action == 'restore_point':
            properties['point'] = {'type': 'string', 'enum': list(item['fields']['point'])}
            required.append('point')
        elif action == 'restore_file':
            properties['file'] = {'type': 'string', 'enum': list(item['fields']['file'])}
            required.append('file')
        elif action == 'restart_service':
            properties['unit'] = {'type': 'string', 'enum': list(item['fields']['unit'])}
            required.append('unit')
        variants.append({'type': 'object', 'properties': properties, 'required': required,
                         'additionalProperties': False})
    actions = {'type': 'array', 'maxItems': MAX_ACTIONS}
    if variants:
        actions['items'] = {'anyOf': variants}
    else:
        actions['maxItems'] = 0
    return {
        'type': 'object',
        'properties': {'diagnosis': {'type': 'string', 'maxLength': 240}, 'actions': actions},
        'required': ['diagnosis', 'actions'],
        'additionalProperties': False,
    }


def build_ai_messages(report, baseline):
    issues = []
    for issue in report.get('issues', [])[:MAX_ISSUES_IN_PROMPT]:
        item = {}
        for key in ('code', 'file', 'path', 'unit', 'kernel', 'detail'):
            if key in issue:
                item[key] = sanitize_text(issue[key], 160) if isinstance(issue[key], str) else issue[key]
        issues.append(item)
    points = []
    for raw in report.get('restore_points', [])[:MAX_RESTORE_POINTS_IN_REPORT]:
        if not isinstance(raw, dict):
            continue
        point_id = raw.get('id')
        if not isinstance(point_id, str) or not POINT_ID.fullmatch(point_id):
            continue
        item = {'id': point_id, 'healthy': raw.get('healthy') is True}
        if isinstance(raw.get('created'), str):
            item['created'] = sanitize_text(raw['created'], 40)
        if isinstance(raw.get('reason'), str):
            item['reason'] = sanitize_text(raw['reason'], 40)
        if isinstance(raw.get('files'), int):
            item['files'] = raw['files']
        if isinstance(raw.get('stored'), int):
            item['stored'] = raw['stored']
        points.append(item)
    payload = {'issues': issues, 'restore_points': points,
               'allowed_actions': prompt_catalog(report, baseline)}
    prompt = RESTORE_SYSTEM_PROMPT if points and report_has_file_issue(report) else SYSTEM_PROMPT
    return [{'role': 'system', 'content': prompt},
            {'role': 'user', 'content': json.dumps(payload, separators=(',', ':'))}]


def ask_local_ai(messages, socket_path=None, timeout=DEFAULT_TIMEOUT, schema=None):
    path = Path(socket_path) if socket_path else ai_socket()
    request = {'messages': messages, 'max_tokens': 120}
    if schema is not None:
        request['response_format'] = {
            'type': 'json_schema',
            'json_schema': {'name': 'aether_repair_plan', 'strict': True, 'schema': schema},
        }
    raw = json.dumps(request, separators=(',', ':')).encode('utf-8')
    if len(raw) > 60000:
        raise AIUnavailable('request is too large for the local AI planner')
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    connection.settimeout(timeout)
    try:
        connection.connect(str(path))
        connection.sendall(raw + b'\n')
        connection.shutdown(socket.SHUT_WR)
        chunks = []
        total = 0
        while True:
            block = connection.recv(65536)
            if not block:
                break
            total += len(block)
            if total > 262144:
                raise AIUnavailable('the local AI reply is too large')
            chunks.append(block)
            if b'\n' in block:
                break
        data = b''.join(chunks).split(b'\n', 1)[0]
        if not data:
            raise AIUnavailable('the local AI service closed without a reply')
        value = json.loads(data.decode('utf-8', errors='replace'))
    except (OSError, ValueError) as exc:
        raise AIUnavailable('local AI planner is unavailable: ' + type(exc).__name__) from None
    finally:
        connection.close()
    if not isinstance(value, dict) or not value.get('ok') or not isinstance(value.get('answer'), str):
        error = value.get('error') if isinstance(value, dict) else None
        raise AIUnavailable(sanitize_text(error or 'the local AI service returned an error', 160))
    return value


def extract_model_json(answer):
    if not isinstance(answer, str) or len(answer) > MAX_AI_REPLY:
        raise ValueError('reply is missing or too long')
    text = answer.strip()
    fenced = re.match(r'^```(?:json)?\s*(.*?)\s*```$', text, flags=re.S)
    if fenced:
        text = fenced.group(1)
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find('{'), text.rfind('}')
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except ValueError:
                pass
        raise ValueError('reply is not valid JSON') from None


def validate_plan(value, report, baseline):
    """Accept only catalog actions that match detected issues. Returns (plan, errors)."""
    errors = []
    if not isinstance(value, dict):
        return None, ['reply must be a JSON object']
    diagnosis = value.get('diagnosis', '')
    if not isinstance(diagnosis, str):
        errors.append('diagnosis must be text')
    elif len(diagnosis) > 400:
        errors.append('diagnosis is too long')
    raw_actions = value.get('actions')
    if not isinstance(raw_actions, list):
        return None, ['actions must be a list']
    if len(raw_actions) > MAX_ACTIONS:
        errors.append('too many actions')
    file_issues = {}
    unit_issues = {}
    codes = set()
    for issue in report.get('issues', []):
        if not isinstance(issue, dict):
            continue
        code = issue.get('code')
        if isinstance(code, str):
            codes.add(code)
            if code in FILE_ISSUES and isinstance(issue.get('file'), str):
                file_issues.setdefault(issue['file'], set()).add(code)
            if code in SERVICE_ISSUES and isinstance(issue.get('unit'), str):
                unit_issues.setdefault(issue['unit'], set()).add(code)
    restorable = set(restorable_ids(baseline))
    valid_points = set(restore_point_ids(report))
    plan = []
    seen = set()
    for item in raw_actions:
        if not isinstance(item, dict):
            errors.append('each action must be an object')
            continue
        action = item.get('action')
        if not isinstance(action, str):
            errors.append('action id must be text')
            continue
        normalized = None
        if action == 'restore_point':
            point_id = item.get('point')
            if not isinstance(point_id, str) or not POINT_ID.fullmatch(point_id):
                errors.append('restore_point needs a valid point id')
            elif point_id not in valid_points:
                errors.append('restore_point ' + sanitize_text(point_id, 60) + ' is not available')
            elif not report_has_file_issue(report):
                errors.append('restore_point does not match a reported file issue')
            elif any(existing.get('action') == 'restore_point' for existing in plan):
                errors.append('only one restore_point action is allowed')
            else:
                normalized = {'action': 'restore_point', 'point': point_id}
        elif action == 'restore_file':
            file_id = item.get('file')
            if not isinstance(file_id, str):
                errors.append('restore_file needs a file id')
            elif file_id not in restorable:
                errors.append('restore_file cannot restore ' + sanitize_text(file_id, 50))
            elif file_id not in file_issues:
                errors.append('restore_file ' + file_id + ' does not match a reported file issue')
            else:
                normalized = {'action': 'restore_file', 'file': file_id}
        elif action == 'restart_service':
            unit_id = item.get('unit')
            if not isinstance(unit_id, str) or unit_id not in RESTARTABLE_UNITS:
                errors.append('restart_service unit is not allowlisted')
            elif unit_id not in unit_issues:
                errors.append('restart_service ' + unit_id + ' does not match a reported service issue')
            else:
                normalized = {'action': 'restart_service', 'unit': unit_id}
        elif action == 'enable_display_manager':
            if 'display_manager_link' not in codes:
                errors.append('enable_display_manager does not match a reported issue')
            else:
                normalized = {'action': 'enable_display_manager'}
        elif action == 'finish_package_setup':
            if 'package_audit' not in codes:
                errors.append('finish_package_setup does not match a reported issue')
            else:
                normalized = {'action': 'finish_package_setup'}
        elif action == 'rebuild_initramfs':
            if 'missing_initramfs' not in codes:
                errors.append('rebuild_initramfs does not match a reported issue')
            else:
                normalized = {'action': 'rebuild_initramfs'}
        else:
            errors.append('unknown action: ' + sanitize_text(action, 40))
        if normalized:
            key = json.dumps(normalized, sort_keys=True)
            if key not in seen:
                seen.add(key)
                plan.append(normalized)
    if errors:
        return None, errors[:6]
    # A restore point holds the files that restore_file would restore. If the
    # model picks both, keep the point action so the older state is not
    # overwritten by individual pristine copies.
    if any(action.get('action') == 'restore_point' for action in plan):
        plan = [action for action in plan if action.get('action') != 'restore_file']
    return plan, []


def fallback_plan(report, baseline, root=None):
    """Deterministic plan from detected issues, used when AI is absent or misses fixes."""
    root = Path(root) if root else system_root()
    files = {entry['id']: entry for entry in baseline['files']}
    first, restores, rebuild, package, restarts = [], [], [], [], []
    healthy_points = [point_id for point_id in restore_point_ids(report)
                      if any(isinstance(item, dict) and item.get('id') == point_id
                             and item.get('healthy') is True for item in report.get('restore_points', []))]
    point_action = []
    if report_has_file_issue(report) and healthy_points:
        point_action = [{'action': 'restore_point', 'point': max(healthy_points)}]
    issues = report.get('issues', [])
    for issue in issues:
        code = issue.get('code')
        if code == 'display_manager_link' and not first:
            first.append({'action': 'enable_display_manager'})
        if code in FILE_ISSUES and not point_action:
            identifier = issue.get('file')
            entry = files.get(identifier)
            if entry and entry['restore'] and identifier not in restores:
                restores.append(identifier)
        if code == 'missing_initramfs' and not rebuild and (root / 'usr/bin/aether-mkinitramfs').is_file():
            rebuild.append({'action': 'rebuild_initramfs'})
        if code == 'package_audit' and not package and (root / 'usr/bin/dpkg').is_file():
            package.append({'action': 'finish_package_setup'})
        if code in SERVICE_ISSUES:
            unit = issue.get('unit')
            if unit in RESTARTABLE_UNITS and unit not in restarts:
                restarts.append(unit)
    return (first + point_action
            + [{'action': 'restore_file', 'file': name} for name in sorted(restores)]
            + rebuild + package
            + [{'action': 'restart_service', 'unit': unit} for unit in restarts])


def choose_plan(report, baseline, root=None, allow_ai=True, ai_ask=None, timeout=DEFAULT_TIMEOUT):
    fallback = fallback_plan(report, baseline, root=root)
    ai_info = {'attempted': False, 'used': False, 'model': None, 'error': None}
    diagnosis = ''
    if allow_ai and report.get('issues') and prompt_catalog(report, baseline):
        ai_info['attempted'] = True
        try:
            messages = build_ai_messages(report, baseline)
            if ai_ask is not None:
                result = ai_ask(messages)
            else:
                result = ask_local_ai(messages, schema=response_schema(report, baseline))
            if isinstance(result, dict):
                answer = result.get('answer')
                model = result.get('model')
            else:
                answer, model = result, None
            if isinstance(model, str):
                ai_info['model'] = sanitize_text(model, 80)
            value = extract_model_json(answer)
            plan, errors = validate_plan(value, report, baseline)
            if errors:
                raise ValueError('; '.join(errors))
            ai_info['used'] = True
            diagnosis = sanitize_text(value.get('diagnosis', ''), 400)
            if plan or not fallback:
                return {'actions': plan, 'planner': 'ai', 'diagnosis': diagnosis, 'ai': ai_info}
            ai_info['error'] = 'the local AI proposed no action; a rule-based plan was used'
        except (AIUnavailable, ValueError) as exc:
            ai_info['error'] = sanitize_text(str(exc), 200)
        except Exception as exc:  # Never let a planner defect stop the safety net.
            ai_info['error'] = 'AI planner failed: ' + type(exc).__name__
    if fallback:
        return {'actions': fallback, 'planner': 'rules', 'diagnosis': diagnosis, 'ai': ai_info}
    return {'actions': [], 'planner': 'ai' if ai_info['used'] else 'none',
            'diagnosis': diagnosis, 'ai': ai_info}


def _result(action, status, detail, **params):
    value = {'action': action['action'], 'status': status, 'detail': sanitize_text(detail, 200)}
    if params:
        value['params'] = params
    return value


def apply_actions(actions, report, baseline, root=None, share=None, runner=subprocess.run,
                  systemctl_path=None, dry_run=False, restore_state=None):
    """Apply validated actions. Returns one result record per action. Never uses a shell."""
    root = Path(root) if root else system_root()
    share = Path(share) if share else share_dir()
    restore_state = Path(restore_state) if restore_state else restore_state_dir()
    entries = baseline['by_id']
    codes = {issue.get('code') for issue in report.get('issues', [])}
    results = []
    for action in actions:
        name = action.get('action') if isinstance(action, dict) else None
        if name == 'restore_point' and set(action) == {'action', 'point'}:
            point_id = action['point']
            if not isinstance(point_id, str) or point_id not in restore_point_ids(report):
                results.append(_result(action, 'skipped', 'restore point is not available', point=str(point_id)))
                continue
            if dry_run:
                results.append(_result(action, 'planned', 'would restore system files from restore point ' + point_id,
                                       point=point_id))
                continue
            results.append(_restore_point(action, point_id, baseline, share, root, restore_state))
        elif name == 'restore_file' and set(action) == {'action', 'file'}:
            identifier = action['file']
            entry = entries.get(identifier)
            if not entry or not entry['restore']:
                results.append(_result(action, 'skipped', 'file is not restorable', file=str(identifier)))
                continue
            if dry_run:
                results.append(_result(action, 'planned', 'would restore ' + entry['path'], file=identifier))
                continue
            results.append(_restore_file(action, entry, share, root))
        elif name == 'restart_service' and set(action) == {'action', 'unit'}:
            unit = action['unit']
            if unit not in RESTARTABLE_UNITS or unit not in {
                    issue.get('unit') for issue in report.get('issues', []) if issue.get('code') in SERVICE_ISSUES}:
                results.append(_result(action, 'skipped', 'service is not allowlisted for the reported issue', unit=str(unit)))
                continue
            if dry_run:
                results.append(_result(action, 'planned', 'would restart ' + unit, unit=unit))
                continue
            command = systemctl_path or '/usr/bin/systemctl'
            result = _run(runner, [command, 'restart', unit], timeout=90)
            if result is not None and result.returncode == 0:
                results.append(_result(action, 'ok', 'restarted ' + unit, unit=unit))
            else:
                results.append(_result(action, 'failed', 'systemctl restart failed', unit=unit))
        elif name == 'enable_display_manager' and set(action) == {'action'}:
            if 'display_manager_link' not in codes:
                results.append(_result(action, 'skipped', 'no display-manager issue was reported'))
                continue
            if dry_run:
                results.append(_result(action, 'planned', 'would enable lightdm.service'))
                continue
            command = systemctl_path or '/usr/bin/systemctl'
            result = _run(runner, [command, 'enable', 'lightdm.service'], timeout=30)
            if result is not None and result.returncode == 0:
                results.append(_result(action, 'ok', 'enabled lightdm.service'))
            else:
                results.append(_result(action, 'failed', 'systemctl enable failed'))
        elif name == 'finish_package_setup' and set(action) == {'action'}:
            if 'package_audit' not in codes:
                results.append(_result(action, 'skipped', 'no package issue was reported'))
                continue
            if dry_run:
                results.append(_result(action, 'planned', 'would run dpkg --configure -a'))
                continue
            env = dict(os.environ, DEBIAN_FRONTEND='noninteractive')
            result = _run(runner, ['/usr/bin/dpkg', '--configure', '-a'], timeout=300, env=env)
            if result is not None and result.returncode == 0:
                results.append(_result(action, 'ok', 'finished package setup'))
            else:
                results.append(_result(action, 'failed', 'dpkg --configure -a failed'))
        elif name == 'rebuild_initramfs' and set(action) == {'action'}:
            kernels = [issue.get('kernel') for issue in report.get('issues', [])
                       if issue.get('code') == 'missing_initramfs' and isinstance(issue.get('kernel'), str)
                       and KERNEL.fullmatch(issue['kernel'])]
            if not kernels:
                results.append(_result(action, 'skipped', 'no missing initramfs was reported'))
                continue
            if dry_run:
                results.append(_result(action, 'planned', 'would rebuild initramfs for ' + ', '.join(kernels)))
                continue
            if not (root / 'usr/bin/aether-mkinitramfs').is_file():
                results.append(_result(action, 'failed', 'aether-mkinitramfs is not installed'))
                continue
            if not (root / 'boot').is_dir():
                results.append(_result(action, 'failed', '/boot is unavailable'))
                continue
            status, detail = 'ok', 'rebuilt initramfs for ' + ', '.join(kernels)
            for kernel in kernels:
                result = _run(runner, ['/usr/bin/aether-mkinitramfs', '/boot/initramfs-' + kernel + '.img'], timeout=300)
                image = root / ('boot/initramfs-' + kernel + '.img')
                if result is None or result.returncode != 0 or not image.is_file() or image.stat().st_size == 0:
                    status, detail = 'failed', 'initramfs rebuild failed for ' + kernel
                    break
            results.append(_result(action, status, detail))
        else:
            results.append(_result({'action': sanitize_text(name or 'invalid', 40)}, 'skipped',
                                   'action is not in the repair catalog'))
    return results


def _restore_file(action, entry, share, root):
    identifier = entry['id']
    source = share / 'pristine' / identifier
    try:
        if not source.is_file() or source.is_symlink():
            return _result(action, 'failed', 'repair store file is missing', file=identifier)
        data = source.read_bytes()
        if len(data) != entry['size'] or sha256_bytes(data) != entry['sha256']:
            return _result(action, 'failed', 'repair store file failed verification', file=identifier)
    except OSError:
        return _result(action, 'failed', 'repair store file cannot be read', file=identifier)
    target = root / entry['path'].lstrip('/')
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix='.aether-repair-', dir=str(target.parent))
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp, entry['mode'])
            if hasattr(os, 'geteuid') and os.geteuid() == 0 and root == Path('/'):
                os.chown(temp, 0, 0)
            if os.path.isdir(target) and not os.path.islink(target):
                raise OSError('target is a directory')
            os.replace(temp, target)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
        link = entry.get('link')
        if link:
            link_path = root / link['path'].lstrip('/')
            if not (os.path.islink(link_path) and os.readlink(link_path) == link['target']):
                link_path.parent.mkdir(parents=True, exist_ok=True)
                temp_link = link_path.with_name('.aether-repair-link-' + identifier)
                try:
                    if os.path.lexists(temp_link):
                        os.unlink(temp_link)
                    os.symlink(link['target'], temp_link)
                    os.replace(temp_link, link_path)
                finally:
                    if os.path.lexists(temp_link) and os.path.islink(temp_link):
                        os.unlink(temp_link)
        try:
            parent = os.open(str(target.parent), os.O_DIRECTORY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        except OSError:
            pass
        if sha256_file(target) != entry['sha256']:
            return _result(action, 'failed', 'restored file failed verification', file=identifier)
    except OSError as exc:
        return _result(action, 'failed', 'restore failed: ' + type(exc).__name__, file=identifier)
    return _result(action, 'ok', 'restored ' + entry['path'], file=identifier)


def point_entries_fingerprint(entries):
    canonical = json.dumps(entries, sort_keys=True, separators=(',', ':'))
    return sha256_bytes(canonical.encode('utf-8'))


def _capture_restore_entries(baseline, root, share):
    """Read critical files into a restore-point entry list. Unchanged files are not copied."""
    entries = []
    stored = {}
    for entry in baseline['files']:
        target = Path(root) / entry['path'].lstrip('/')
        link_state = None
        base_link = entry.get('link')
        if base_link:
            link_path = Path(root) / base_link['path'].lstrip('/')
            try:
                if os.path.islink(link_path):
                    link_state = {'target': os.readlink(link_path)}
            except OSError:
                link_state = None
        try:
            info = os.lstat(target)
            if not stat.S_ISREG(info.st_mode):
                continue
            data = target.read_bytes()
        except OSError:
            continue
        digest = sha256_bytes(data)
        item = {'id': entry['id'], 'sha256': digest, 'size': len(data),
                'mode': stat.S_IMODE(info.st_mode) & 0o777,
                'stored': digest != entry['sha256']}
        if link_state and base_link:
            item['link'] = link_state
        if item['stored']:
            stored[entry['id']] = data
        entries.append(item)
    return entries, stored


def _point_directories(restore_state):
    restore_state = Path(restore_state)
    try:
        children = sorted(restore_state.iterdir(), key=lambda path: path.name, reverse=True)
    except OSError:
        return []
    return [path for path in children
            if POINT_ID.fullmatch(path.name) and not path.is_symlink() and path.is_dir()]


def load_restore_point(restore_state, point_id, baseline):
    """Load and validate one restore point manifest against the repair baseline."""
    if not isinstance(point_id, str) or not POINT_ID.fullmatch(point_id):
        raise RepairError('restore point id is invalid')
    directory = Path(restore_state) / point_id
    if directory.is_symlink() or not directory.is_dir():
        raise RepairError('restore point is missing')
    try:
        raw = (directory / 'manifest.json').read_bytes()
    except OSError:
        raise RepairError('restore point manifest cannot be read') from None
    if len(raw) > MAX_POINT_MANIFEST:
        raise RepairError('restore point manifest is too large')
    try:
        value = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        raise RepairError('restore point manifest is not valid JSON') from None
    expected = {'schema', 'id', 'created', 'reason', 'healthy', 'note', 'fingerprint', 'files'}
    if not isinstance(value, dict) or set(value) != expected:
        raise RepairError('restore point manifest has an unsupported format')
    if value.get('schema') != RESTORE_SCHEMA or value.get('id') != point_id:
        raise RepairError('restore point manifest has an unsupported schema or id')
    created = value.get('created')
    if not isinstance(created, str) or not CREATED.fullmatch(created):
        raise RepairError('restore point manifest has an invalid time')
    reason = value.get('reason')
    if reason not in RESTORE_REASONS:
        raise RepairError('restore point manifest has an invalid reason')
    healthy = value.get('healthy')
    if not isinstance(healthy, bool):
        raise RepairError('restore point manifest has an invalid health flag')
    note = value.get('note')
    if not isinstance(note, str) or len(note) > 120 or note != sanitize_text(note, 120):
        raise RepairError('restore point manifest has an invalid note')
    fingerprint = value.get('fingerprint')
    if not isinstance(fingerprint, str) or not SHA256.fullmatch(fingerprint):
        raise RepairError('restore point manifest has an invalid fingerprint')
    raw_files = value.get('files')
    if not isinstance(raw_files, list) or not 1 <= len(raw_files) <= MAX_POINT_FILES:
        raise RepairError('restore point manifest has an invalid file list')
    entries = []
    seen = set()
    for raw_entry in raw_files:
        if not isinstance(raw_entry, dict):
            raise RepairError('restore point manifest entry is invalid')
        if not set(raw_entry) <= {'id', 'sha256', 'size', 'mode', 'stored', 'link'}:
            raise RepairError('restore point manifest entry has unknown fields')
        identifier = raw_entry.get('id')
        if not isinstance(identifier, str) or not ID.fullmatch(identifier) or identifier in seen:
            raise RepairError('restore point manifest has an invalid or duplicate file id')
        seen.add(identifier)
        base = baseline['by_id'].get(identifier)
        if base is None:
            raise RepairError('restore point manifest names an unknown file')
        digest = raw_entry.get('sha256')
        size = raw_entry.get('size')
        mode = raw_entry.get('mode')
        stored = raw_entry.get('stored')
        if not isinstance(digest, str) or not SHA256.fullmatch(digest):
            raise RepairError('restore point manifest entry has an invalid digest')
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise RepairError('restore point manifest entry has an invalid size')
        if not isinstance(mode, int) or isinstance(mode, bool) or not 0 <= mode <= 0o777:
            raise RepairError('restore point manifest entry has an invalid mode')
        if not isinstance(stored, bool):
            raise RepairError('restore point manifest entry has an invalid stored flag')
        if stored != (digest != base['sha256']):
            raise RepairError('restore point manifest entry has inconsistent storage metadata')
        if not stored and (size != base['size'] or digest != base['sha256']):
            raise RepairError('restore point manifest entry does not match the baseline')
        entry = {'id': identifier, 'sha256': digest, 'size': size, 'mode': mode, 'stored': stored}
        link = raw_entry.get('link')
        if link is not None:
            if not base.get('link') or not isinstance(link, dict) or set(link) != {'target'}:
                raise RepairError('restore point manifest has invalid symlink data')
            target = link.get('target')
            if not isinstance(target, str) or not target or len(target) > 200 or '\x00' in target:
                raise RepairError('restore point manifest has an invalid symlink target')
            entry['link'] = {'target': target}
        entries.append(entry)
    if point_entries_fingerprint(entries) != fingerprint:
        raise RepairError('restore point manifest failed its integrity check')
    return {'schema': RESTORE_SCHEMA, 'id': point_id, 'created': created, 'reason': reason,
            'healthy': healthy, 'note': note, 'fingerprint': fingerprint, 'entries': entries}


def list_restore_points(restore_state, baseline):
    """Return valid restore points, newest first. Corrupt points are skipped."""
    points = []
    for directory in _point_directories(restore_state):
        try:
            points.append(load_restore_point(restore_state, directory.name, baseline))
        except RepairError:
            continue
    return points


def point_summary(point):
    entries = point.get('entries', [])
    return {'id': point['id'], 'created': point['created'], 'reason': point['reason'],
            'healthy': point['healthy'] is True, 'files': len(entries),
            'stored': sum(1 for entry in entries if entry.get('stored'))}


def prune_restore_points(restore_state, baseline, keep=KEEP_AUTO_POINTS):
    """Keep the newest automatic restore points. Manual points are never removed."""
    auto = []
    for directory in _point_directories(restore_state):
        try:
            point = load_restore_point(restore_state, directory.name, baseline)
        except RepairError:
            continue
        if point['reason'] in AUTO_RESTORE_REASONS:
            auto.append(directory)
    for directory in auto[keep:]:
        try:
            shutil.rmtree(directory)
        except OSError:
            pass


def create_restore_point(root=None, share=None, restore_state=None, baseline=None, reason='manual',
                         healthy=None, note='', offline=False, runner=subprocess.run, captured=None):
    """Create a verified restore point of the critical system files."""
    if reason not in RESTORE_REASONS:
        raise RepairError('restore point reason is invalid')
    root = Path(root) if root else system_root()
    share = Path(share) if share else share_dir()
    restore_state = Path(restore_state) if restore_state else restore_state_dir()
    baseline = baseline or load_baseline(share)
    if healthy is None:
        healthy = not collect_issues(root=root, share=share, baseline=baseline,
                                     runner=runner, offline=offline)
    entries, stored = captured if captured is not None else _capture_restore_entries(baseline, root, share)
    if not entries:
        raise RepairError('no critical files are available for a restore point')
    note = sanitize_text(note, 120)
    total_bytes = sum(len(data) for data in stored.values())
    try:
        restore_state.mkdir(parents=True, exist_ok=True, mode=0o755)
    except OSError as exc:
        raise RepairError('restore store cannot be created: ' + type(exc).__name__) from None
    if restore_state.is_symlink() or not restore_state.is_dir():
        raise RepairError('restore store is not a directory')
    try:
        free = shutil.disk_usage(str(restore_state)).free
    except OSError:
        free = 0
    if free < total_bytes + MIN_RESTORE_FREE_BYTES:
        raise RepairError('not enough free space for a restore point')
    now = time.time()
    micros = int((now - int(now)) * 1000000)
    point_id = (time.strftime('%Y%m%dT%H%M%S', time.gmtime(now)) + '%06d' % micros
                + '-' + uuid.uuid4().hex[:8])
    manifest = {
        'schema': RESTORE_SCHEMA, 'id': point_id, 'created': utcnow(), 'reason': reason,
        'healthy': bool(healthy), 'note': note,
        'fingerprint': point_entries_fingerprint(entries), 'files': entries,
    }
    directory = restore_state / point_id
    files_dir = directory / 'files'
    try:
        directory.mkdir(mode=0o755)
        files_dir.mkdir(mode=0o700)
        for identifier, data in sorted(stored.items()):
            atomic_bytes(files_dir / identifier, data, 0o600)
        atomic_json(directory / 'manifest.json', manifest, 0o644)
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            os.chown(directory, 0, 0)
            os.chown(files_dir, 0, 0)
            for identifier in stored:
                os.chown(files_dir / identifier, 0, 0)
    except OSError as exc:
        shutil.rmtree(directory, ignore_errors=True)
        raise RepairError('restore point cannot be written: ' + type(exc).__name__) from None
    prune_restore_points(restore_state, baseline)
    result = dict(manifest)
    result['stored_bytes'] = total_bytes
    return result


def maybe_create_restore_point(root=None, share=None, restore_state=None, baseline=None,
                               reason='healthy', note='', offline=False, runner=subprocess.run):
    """Create a healthy restore point only when the critical files changed."""
    if reason not in RESTORE_REASONS:
        raise RepairError('restore point reason is invalid')
    root = Path(root) if root else system_root()
    share = Path(share) if share else share_dir()
    restore_state = Path(restore_state) if restore_state else restore_state_dir()
    baseline = baseline or load_baseline(share)
    entries, stored = _capture_restore_entries(baseline, root, share)
    if not entries:
        raise RepairError('no critical files are available for a restore point')
    fingerprint = point_entries_fingerprint(entries)
    points = list_restore_points(restore_state, baseline)
    if points and points[0]['healthy'] and points[0]['fingerprint'] == fingerprint:
        return None
    return create_restore_point(root=root, share=share, restore_state=restore_state, baseline=baseline,
                                reason=reason, healthy=True, note=note, offline=offline, runner=runner,
                                captured=(entries, stored))


def _restore_point(action, point_id, baseline, share, root, restore_state):
    """Restore the manifest files from one verified point. Fails closed on bad data."""
    try:
        point = load_restore_point(restore_state, point_id, baseline)
    except RepairError as exc:
        return _result(action, 'failed', sanitize_text(str(exc), 160), point=point_id)
    loaded = []
    total = 0
    try:
        for entry in point['entries']:
            identifier = entry['id']
            base = baseline['by_id'][identifier]
            if entry['stored']:
                source = Path(restore_state) / point_id / 'files' / identifier
            else:
                source = Path(share) / 'pristine' / identifier
            if source.is_symlink() or not source.is_file():
                return _result(action, 'failed', 'restore point source is missing', point=point_id)
            data = source.read_bytes()
            if len(data) != entry['size'] or sha256_bytes(data) != entry['sha256']:
                return _result(action, 'failed', 'restore point source failed verification', point=point_id)
            total += len(data)
            if total > MAX_RESTORE_BYTES:
                return _result(action, 'failed', 'restore point is too large', point=point_id)
            loaded.append((entry, base, data))
    except OSError:
        return _result(action, 'failed', 'restore point source cannot be read', point=point_id)
    restored = 0
    for entry, base, data in loaded:
        identifier = entry['id']
        target = Path(root) / base['path'].lstrip('/')
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(prefix='.aether-restore-', dir=str(target.parent))
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(temp, entry['mode'])
                if hasattr(os, 'geteuid') and os.geteuid() == 0 and Path(root) == Path('/'):
                    os.chown(temp, 0, 0)
                if os.path.isdir(target) and not os.path.islink(target):
                    raise OSError('target is a directory')
                os.replace(temp, target)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
            link = entry.get('link')
            if link and base.get('link'):
                link_path = Path(root) / base['link']['path'].lstrip('/')
                if not (os.path.islink(link_path) and os.readlink(link_path) == link['target']):
                    link_path.parent.mkdir(parents=True, exist_ok=True)
                    temp_link = link_path.with_name('.aether-restore-link-' + identifier)
                    try:
                        if os.path.lexists(temp_link):
                            os.unlink(temp_link)
                        os.symlink(link['target'], temp_link)
                        os.replace(temp_link, link_path)
                    finally:
                        if os.path.lexists(temp_link) and os.path.islink(temp_link):
                            os.unlink(temp_link)
            try:
                parent = os.open(str(target.parent), os.O_DIRECTORY)
                try:
                    os.fsync(parent)
                finally:
                    os.close(parent)
            except OSError:
                pass
            if sha256_file(target) != entry['sha256']:
                return _result(action, 'failed', 'restored file failed verification', point=point_id)
            restored += 1
        except OSError as exc:
            return _result(action, 'failed', 'restore failed: ' + type(exc).__name__, point=point_id)
    return _result(action, 'ok', 'restored %d files from restore point %s' % (restored, point_id),
                   point=point_id)


def read_status(state=None):
    path = (Path(state) if state else state_dir()) / 'last-run.json'
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def _action_key(action):
    return json.dumps(action, sort_keys=True)


def _record_status(state, status, append_history=True, filename='last-run.json', history_name='history.jsonl'):
    state = Path(state)
    state.mkdir(parents=True, exist_ok=True, mode=0o755)
    try:
        os.chmod(state, 0o755)
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            os.chown(state, 0, 0)
    except OSError:
        pass
    atomic_json(state / filename, status, 0o644)
    if append_history:
        history = state / history_name
        try:
            if history.exists() and history.stat().st_size > 512 * 1024:
                os.replace(history, state / (history_name.replace('.jsonl', '.1.jsonl')))
        except OSError:
            pass
        summary = {key: status.get(key) for key in
                   ('schema', 'time', 'trigger', 'outcome', 'planner', 'summary', 'healthy',
                    'restore_point_before', 'restore_point_after')}
        summary['actions'] = [{'action': item.get('action'), 'status': item.get('status'),
                               **({'file': item['params']['file']} if 'file' in item.get('params', {}) else {}),
                               **({'unit': item['params']['unit']} if 'unit' in item.get('params', {}) else {}),
                               **({'point': item['params']['point']} if 'point' in item.get('params', {}) else {})}
                              for item in status.get('actions', [])]
        try:
            fd = os.open(str(history), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, 'a', encoding='utf-8') as stream:
                stream.write(json.dumps(summary, sort_keys=True) + '\n')
            os.chmod(history, 0o600)
        except OSError:
            pass


def _summary(status):
    ok = [item for item in status.get('actions', []) if item.get('status') == 'ok']
    issues = len(status.get('issues_after', []))
    if status.get('outcome') == 'healthy':
        return 'No problems were found.'
    if status.get('outcome') == 'restored':
        return 'Aether restored system files from a verified restore point.'
    if status.get('outcome') == 'repaired':
        return 'Aether repaired %d problem%s automatically.' % (len(ok), '' if len(ok) == 1 else 's')
    if ok:
        return 'Aether repaired %d problem%s, but %d issue%s need review.' % (
            len(ok), '' if len(ok) == 1 else 's', issues, '' if issues == 1 else 's')
    return 'Aether found %d problem%s that it could not repair automatically.' % (
        issues, '' if issues == 1 else 's')


def run_repair(trigger='manual', root=None, share=None, state=None, disabled=None, ai_plan_socket=None,
               offline=False, allow_ai=True, dry_run=False, force=False,
               ai_ask=None, runner=subprocess.run, systemctl_path=None, restore_state=None):
    root = Path(root) if root else system_root()
    share = Path(share) if share else share_dir()
    state = Path(state) if state else state_dir()
    restore_state = Path(restore_state) if restore_state else restore_state_dir()
    disabled = Path(disabled) if disabled else disabled_path()
    if trigger == 'auto':
        if disabled.exists():
            return {'schema': SCHEMA, 'time': utcnow(), 'time_epoch': int(time.time()), 'trigger': trigger,
                    'outcome': 'disabled', 'healthy': None, 'planner': 'none', 'diagnosis': '',
                    'actions': [], 'issues_before': [], 'issues_after': [],
                    'summary': 'Automatic repair is disabled.'}
        last = read_status(state)
        if (last and not force and last.get('trigger') == 'auto'
                and isinstance(last.get('time_epoch'), int)
                and time.time() - last['time_epoch'] < COOLDOWN_SECONDS):
            last = dict(last)
            last['skipped'] = True
            return last

    baseline = load_baseline(share)
    started = int(time.time())
    issues_before = collect_issues(root=root, share=share, baseline=baseline, runner=runner,
                                   offline=offline)
    status = {
        'schema': SCHEMA, 'time': utcnow(), 'time_epoch': started, 'trigger': trigger,
        'planner': 'none', 'diagnosis': '', 'model': None,
        'ai': {'attempted': False, 'used': False, 'model': None, 'error': None},
        'issues_before': issues_before, 'issues_after': issues_before, 'actions': [],
        'healthy': not issues_before, 'notify': False, 'live': detect_live(root),
        'restore_point_before': None, 'restore_point_after': None, 'restore_point_error': None,
    }
    if not issues_before:
        status['outcome'] = 'healthy'
        status['summary'] = _summary(status)
        if not dry_run:
            try:
                point = maybe_create_restore_point(root=root, share=share, restore_state=restore_state,
                                                   baseline=baseline, reason='healthy', offline=offline,
                                                   runner=runner)
                if point:
                    status['restore_point_after'] = point['id']
            except (RepairError, OSError) as exc:
                status['restore_point_error'] = sanitize_text(str(exc), 160)
            _record_status(state, status)
        return status

    report = {'issues': issues_before}
    selected = choose_plan(report, baseline, root=root, allow_ai=allow_ai, ai_ask=ai_ask)
    status.update({'planner': selected['planner'], 'diagnosis': selected['diagnosis'],
                   'model': selected['ai'].get('model'), 'ai': selected['ai']})
    actions = list(selected['actions'])
    if not actions:
        status['outcome'] = 'needs_attention'
        status['healthy'] = False
        status['summary'] = _summary(status)
        if not dry_run:
            _record_status(state, status)
        return status
    if dry_run:
        planned = apply_actions(actions, report, baseline, root=root, share=share,
                                runner=runner, systemctl_path=systemctl_path, dry_run=True,
                                restore_state=restore_state)
        for item, source in zip(planned, ['ai' if selected['planner'] == 'ai' else 'rules'] * len(planned)):
            item['source'] = source
        status['outcome'] = 'planned'
        status['actions'] = planned
        status['summary'] = _summary(status)
        return status

    try:
        point = create_restore_point(root=root, share=share, restore_state=restore_state,
                                     baseline=baseline, reason='before-repair', healthy=False,
                                     offline=offline, runner=runner)
        status['restore_point_before'] = point['id']
    except (RepairError, OSError) as exc:
        status['restore_point_error'] = sanitize_text(str(exc), 160)

    results = apply_actions(actions, report, baseline, root=root, share=share,
                            runner=runner, systemctl_path=systemctl_path, restore_state=restore_state)
    source = 'ai' if selected['planner'] == 'ai' else 'rules'
    for item in results:
        item['source'] = source
    tried = {_action_key(action) for action in actions}
    issues_after = collect_issues(root=root, share=share, baseline=baseline, runner=runner,
                                  offline=offline)
    # Safety net: apply rule-based fixes for remaining issues that the AI missed.
    if issues_after:
        remaining = fallback_plan({'issues': issues_after}, baseline, root=root)
        remaining = [action for action in remaining if _action_key(action) not in tried]
        if remaining:
            extra = apply_actions(remaining, {'issues': issues_after}, baseline, root=root, share=share,
                                  runner=runner, systemctl_path=systemctl_path,
                                  restore_state=restore_state)
            for item in extra:
                item['source'] = 'rules'
            results.extend(extra)
            tried.update(_action_key(action) for action in remaining)
            issues_after = collect_issues(root=root, share=share, baseline=baseline, runner=runner,
                                          offline=offline)
    status['actions'] = results
    status['issues_after'] = issues_after
    status['healthy'] = not issues_after
    status['notify'] = any(item.get('status') == 'ok' for item in results)
    status['outcome'] = 'repaired' if not issues_after else 'needs_attention'
    if status['outcome'] == 'repaired':
        try:
            point = create_restore_point(root=root, share=share, restore_state=restore_state,
                                         baseline=baseline, reason='after-repair', healthy=True,
                                         offline=offline, runner=runner)
            status['restore_point_after'] = point['id']
        except (RepairError, OSError) as exc:
            if not status['restore_point_error']:
                status['restore_point_error'] = sanitize_text(str(exc), 160)
    status['summary'] = _summary(status)
    _record_status(state, status)
    return status


def run_restore(point=None, trigger='restore', root=None, share=None, state=None, restore_state=None,
                offline=False, allow_ai=True, dry_run=False, ai_ask=None, runner=subprocess.run,
                systemctl_path=None):
    """AI-guided restore from a verified restore point, with a rule-based fallback."""
    root = Path(root) if root else system_root()
    share = Path(share) if share else share_dir()
    state = Path(state) if state else state_dir()
    restore_state = Path(restore_state) if restore_state else restore_state_dir()
    baseline = load_baseline(share)
    chosen_point = None
    if point is not None:
        if not isinstance(point, str) or not POINT_ID.fullmatch(point):
            raise RepairError('restore point id is invalid')
        chosen_point = load_restore_point(restore_state, point, baseline)
    points = list_restore_points(restore_state, baseline)
    started = int(time.time())
    issues_before = collect_issues(root=root, share=share, baseline=baseline, runner=runner,
                                   offline=offline)
    status = {
        'schema': SCHEMA, 'time': utcnow(), 'time_epoch': started, 'trigger': trigger, 'mode': 'restore',
        'planner': 'none', 'diagnosis': '', 'model': None,
        'ai': {'attempted': False, 'used': False, 'model': None, 'error': None},
        'issues_before': issues_before, 'issues_after': issues_before, 'actions': [],
        'healthy': not issues_before, 'notify': False, 'live': detect_live(root),
        'requested_point': point, 'restore_point_before': None, 'restore_point_after': None,
        'restore_point_error': None,
    }
    if point is None and not issues_before:
        status['outcome'] = 'healthy'
        status['summary'] = _summary(status)
        if not dry_run:
            _record_status(state, status, filename='last-restore.json', history_name='restore-history.jsonl')
        return status
    if chosen_point is not None:
        report = {'issues': issues_before, 'restore_points': [point_summary(chosen_point)]}
        extras = [action for action in fallback_plan({'issues': issues_before}, baseline, root=root)
                  if action.get('action') not in ('restore_file', 'restore_point')]
        selected = {'actions': [{'action': 'restore_point', 'point': chosen_point['id']}] + extras,
                    'planner': 'manual', 'diagnosis': '', 'ai': status['ai']}
    else:
        report = {'issues': issues_before,
                  'restore_points': [point_summary(item) for item in points[:MAX_RESTORE_POINTS_IN_REPORT]]}
        selected = choose_plan(report, baseline, root=root, allow_ai=allow_ai, ai_ask=ai_ask)
    status.update({'planner': selected['planner'], 'diagnosis': selected['diagnosis'],
                   'model': selected['ai'].get('model'), 'ai': selected['ai']})
    actions = list(selected['actions'])
    source = 'ai' if selected['planner'] == 'ai' else ('manual' if selected['planner'] == 'manual' else 'rules')
    if not actions:
        status['outcome'] = 'needs_attention'
        status['healthy'] = False
        status['summary'] = _summary(status)
        if not dry_run:
            _record_status(state, status, filename='last-restore.json', history_name='restore-history.jsonl')
        return status
    if dry_run:
        planned = apply_actions(actions, report, baseline, root=root, share=share, runner=runner,
                                systemctl_path=systemctl_path, dry_run=True, restore_state=restore_state)
        for item in planned:
            item['source'] = source
        status['outcome'] = 'planned'
        status['actions'] = planned
        status['summary'] = _summary(status)
        return status
    try:
        safety = create_restore_point(root=root, share=share, restore_state=restore_state,
                                      baseline=baseline, reason='before-restore',
                                      healthy=not issues_before, offline=offline, runner=runner)
        status['restore_point_before'] = safety['id']
    except (RepairError, OSError) as exc:
        status['restore_point_error'] = sanitize_text(str(exc), 160)
    results = apply_actions(actions, report, baseline, root=root, share=share, runner=runner,
                            systemctl_path=systemctl_path, restore_state=restore_state)
    for item in results:
        item['source'] = source
    tried = {_action_key(action) for action in actions}
    issues_after = collect_issues(root=root, share=share, baseline=baseline, runner=runner,
                                  offline=offline)
    if issues_after:
        remaining = fallback_plan({'issues': issues_after}, baseline, root=root)
        remaining = [action for action in remaining if _action_key(action) not in tried]
        if remaining:
            extra = apply_actions(remaining, {'issues': issues_after}, baseline, root=root, share=share,
                                  runner=runner, systemctl_path=systemctl_path,
                                  restore_state=restore_state)
            for item in extra:
                item['source'] = 'rules'
            results.extend(extra)
            tried.update(_action_key(action) for action in remaining)
            issues_after = collect_issues(root=root, share=share, baseline=baseline, runner=runner,
                                          offline=offline)
    status['actions'] = results
    status['issues_after'] = issues_after
    status['healthy'] = not issues_after
    if not issues_after:
        restored = any(item.get('action') == 'restore_point' and item.get('status') == 'ok'
                       for item in results)
        status['outcome'] = 'restored' if restored else 'repaired'
        try:
            after = create_restore_point(root=root, share=share, restore_state=restore_state,
                                         baseline=baseline, reason='after-restore', healthy=True,
                                         offline=offline, runner=runner)
            status['restore_point_after'] = after['id']
        except (RepairError, OSError) as exc:
            if not status['restore_point_error']:
                status['restore_point_error'] = sanitize_text(str(exc), 160)
    else:
        status['outcome'] = 'needs_attention'
    status['summary'] = _summary(status)
    _record_status(state, status, filename='last-restore.json', history_name='restore-history.jsonl')
    return status


def notify_user(state=None):
    status = read_status(state) or {}
    if not status.get('notify') or status.get('trigger') != 'auto':
        return 0
    token = str(status.get('time') or '')
    if not token:
        return 0
    base = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state')))
    marker = base / 'aether-repair' / 'notified'
    try:
        if marker.read_text(encoding='utf-8').strip() == token:
            return 0
    except OSError:
        pass
    if not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        return 0
    ok = [item for item in status.get('actions', []) if item.get('status') == 'ok']
    if status.get('outcome') == 'repaired':
        text = 'Aether repaired %d problem%s automatically.' % (len(ok), '' if len(ok) == 1 else 's')
    else:
        text = 'Aether Repair fixed %d problem and needs review for the rest.' % len(ok)
    popup = shutil.which('kdialog')
    notify = shutil.which('notify-send')
    try:
        if popup:
            result = subprocess.run([popup, '--title', 'Aether Repair', '--passivepopup', text, '10'],
                                    capture_output=True, timeout=15, check=False)
        elif notify:
            result = subprocess.run([notify, '-a', 'Aether Repair', '-t', '8000', text],
                                    capture_output=True, timeout=15, check=False)
        else:
            return 0
    except (OSError, subprocess.TimeoutExpired):
        return 0
    if result.returncode == 0:
        try:
            marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            marker.write_text(token + '\n', encoding='utf-8')
            os.chmod(marker, 0o600)
        except OSError:
            pass
    return 0


def print_status(value):
    if not value:
        print('No Aether Repair run has been recorded yet.')
        return
    print(value.get('summary', ''))
    print('Time: %s' % value.get('time', 'unknown'))
    if value.get('outcome'):
        print('Result: %s' % value['outcome'])
    planner = value.get('planner')
    ai = value.get('ai') or {}
    if planner and planner != 'none':
        line = 'Planner: %s' % planner
        if ai.get('model'):
            line += ' (%s)' % ai['model']
        print(line)
        if ai.get('error'):
            print('AI note: %s' % ai['error'])
    if value.get('diagnosis'):
        print('Diagnosis: %s' % value['diagnosis'])
    if value.get('requested_point'):
        print('Requested restore point: %s' % value['requested_point'])
    if value.get('restore_point_before'):
        print('Safety restore point: %s' % value['restore_point_before'])
    if value.get('restore_point_after'):
        print('Restore point: %s' % value['restore_point_after'])
    if value.get('restore_point_error'):
        print('Restore point note: %s' % value['restore_point_error'])
    for issue in value.get('issues_before', []):
        print('Issue: %s %s' % (issue.get('code'), issue.get('file') or issue.get('unit') or issue.get('kernel') or ''))
    for item in value.get('actions', []):
        params = item.get('params') or {}
        target = params.get('file') or params.get('unit') or params.get('point') or ''
        print('Action: %s %s -> %s (%s)' % (item.get('action'), target, item.get('status'), item.get('detail', '')))


def main(argv=None):
    parser = argparse.ArgumentParser(prog='aether-repair', description='Check, repair and restore Aether system files.')
    sub = parser.add_subparsers(dest='command', required=True)
    status_cmd = sub.add_parser('status', help='show the last repair result')
    status_cmd.add_argument('--json', action='store_true')
    check_cmd = sub.add_parser('check', help='check system integrity without changing anything')
    check_cmd.add_argument('--json', action='store_true')
    check_cmd.add_argument('--offline', action='store_true', help='skip live systemd and boot checks')
    repair_cmd = sub.add_parser('repair', help='check, plan with local AI and apply safe repairs')
    repair_cmd.add_argument('--no-ai', action='store_true', help='use only rule-based repairs')
    repair_cmd.add_argument('--offline', action='store_true')
    repair_cmd.add_argument('--dry-run', action='store_true')
    snapshot_cmd = sub.add_parser('snapshot', help='create a restore point of critical system files')
    snapshot_cmd.add_argument('--note', default='')
    snapshot_cmd.add_argument('--offline', action='store_true', help='skip live systemd and boot checks')
    snapshot_cmd.add_argument('--json', action='store_true')
    restore_cmd = sub.add_parser('restore', help='restore system files to a restore point with the local AI planner')
    restore_cmd.add_argument('--point', default=None, help='restore to this restore point id')
    restore_cmd.add_argument('--list', action='store_true', dest='list_points', help='list restore points')
    restore_cmd.add_argument('--no-ai', action='store_true', help='use only rule-based actions')
    restore_cmd.add_argument('--offline', action='store_true')
    restore_cmd.add_argument('--dry-run', action='store_true')
    restore_cmd.add_argument('--json', action='store_true')
    auto_cmd = sub.add_parser('auto', help='service mode: check and repair, with cooldown')
    auto_cmd.add_argument('--no-ai', action='store_true')
    auto_cmd.add_argument('--force', action='store_true')
    plan_cmd = sub.add_parser('plan', help='plan from a saved issue report (diagnostics)')
    plan_cmd.add_argument('--report', required=True)
    plan_cmd.add_argument('--no-ai', action='store_true')
    sub.add_parser('notify', help='show a desktop notice for the last automatic repair')
    args = parser.parse_args(argv)

    try:
        if args.command == 'status':
            value = read_status()
            if args.json:
                print(json.dumps(value, indent=2, sort_keys=True))
            else:
                print_status(value)
            return 0
        if args.command == 'check':
            baseline = load_baseline()
            issues = collect_issues(baseline=baseline, offline=args.offline)
            report = {'schema': SCHEMA, 'time': utcnow(), 'healthy': not issues, 'issues': issues}
            if args.json:
                print(json.dumps(report, indent=2, sort_keys=True))
            elif issues:
                print('Aether Repair found %d issue(s):' % len(issues))
                for issue in issues:
                    target = issue.get('file') or issue.get('unit') or issue.get('kernel') or ''
                    print('  %s %s' % (issue.get('code'), target))
            else:
                print('No problems were found.')
            return 0 if not issues else 2
        if args.command == 'auto':
            result = run_repair(trigger='auto', allow_ai=not args.no_ai, force=args.force)
            print(result.get('summary', ''))
            print_status(result)
            return 0
        if args.command == 'repair':
            if hasattr(os, 'geteuid') and os.geteuid() != 0 and not args.dry_run:
                raise RepairError('administrator access is required to apply repairs')
            result = run_repair(trigger='manual', allow_ai=not args.no_ai,
                                offline=args.offline, dry_run=args.dry_run)
            print_status(result)
            if result.get('outcome') in ('healthy', 'repaired', 'planned'):
                return 0
            return 2
        if args.command == 'snapshot':
            if hasattr(os, 'geteuid') and os.geteuid() != 0:
                raise RepairError('administrator access is required to create a restore point')
            baseline = load_baseline()
            point = create_restore_point(baseline=baseline, reason='manual', note=args.note,
                                         offline=args.offline)
            if args.json:
                print(json.dumps(point, indent=2, sort_keys=True))
            else:
                stored = sum(1 for entry in point['files'] if entry['stored'])
                print('Restore point %s created: %d files, %d stored copies, %d bytes.' % (
                    point['id'], len(point['files']), stored, point.get('stored_bytes', 0)))
            return 0
        if args.command == 'restore':
            baseline = load_baseline()
            if args.list_points:
                points = list_restore_points(restore_state_dir(), baseline)
                if args.json:
                    print(json.dumps([point_summary(point) for point in points], indent=2, sort_keys=True))
                elif not points:
                    print('No restore points are recorded.')
                else:
                    print('Restore points (newest first):')
                    for point in points:
                        summary = point_summary(point)
                        print('  %s  %s  %s  %s  files=%d stored=%d' % (
                            point['id'], point['created'], point['reason'],
                            'healthy' if point['healthy'] else 'unhealthy',
                            summary['files'], summary['stored']))
                return 0
            if hasattr(os, 'geteuid') and os.geteuid() != 0 and not args.dry_run:
                raise RepairError('administrator access is required to restore system files')
            result = run_restore(point=args.point, offline=args.offline, allow_ai=not args.no_ai,
                                 dry_run=args.dry_run)
            if args.json:
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                print_status(result)
            if result.get('outcome') in ('healthy', 'repaired', 'restored', 'planned'):
                return 0
            return 2
        if args.command == 'plan':
            try:
                report = json.loads(Path(args.report).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                raise RepairError('cannot read the issue report') from None
            if not isinstance(report, dict) or not isinstance(report.get('issues'), list):
                raise RepairError('issue report has an unsupported format')
            baseline = load_baseline()
            selected = choose_plan(report, baseline, allow_ai=not args.no_ai)
            print(json.dumps(selected, indent=2, sort_keys=True))
            return 0
        if args.command == 'notify':
            return notify_user()
    except (RepairError, ValueError, OSError) as exc:
        print('aether-repair: ' + sanitize_text(str(exc), 300), file=sys.stderr)
        return 1
    return 1


if __name__ == '__main__':
    sys.exit(main())
