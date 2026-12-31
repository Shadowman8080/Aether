#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline tests for Aether Repair. They use temporary roots and a fake AI planner."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aether_repair as repair  # noqa: E402
import ai_gateway  # noqa: E402
_ui_loader = importlib.machinery.SourceFileLoader(
    'aether_restore_ui', str(Path(__file__).resolve().parent / 'aether-restore-ui'))
restore_ui = importlib.util.module_from_spec(importlib.util.spec_from_loader(_ui_loader.name, _ui_loader))
_ui_loader.exec_module(restore_ui)

VALID_CONF = ('[LightDM]\ngreeter-user=lightdm\n[Seat:*]\n'
              'greeter-session=aether\nsession-wrapper=/usr/bin/aether-session\n')


class Result:
    def __init__(self, returncode=0, stdout='', stderr=''):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def add_file(root, path, data, mode=0o644):
    target = Path(root) / path.lstrip('/')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data if isinstance(data, bytes) else data.encode())
    target.chmod(mode)
    return target


def make_store(tmp, mutate=None):
    tmp = Path(tmp)
    root, share, state = tmp / 'root', tmp / 'share', tmp / 'state'
    root.mkdir(parents=True)
    share.mkdir(mode=0o755)
    pristine = share / 'pristine'
    pristine.mkdir()
    entries = []

    def add(identifier, path, data, mode):
        data = data if isinstance(data, bytes) else data.encode()
        add_file(root, path, data, mode)
        (pristine / identifier).write_bytes(data)
        entries.append({'id': identifier, 'path': path, 'sha256': repair.sha256_bytes(data),
                        'size': len(data), 'mode': mode, 'restore': True})

    add('lightdm_conf', '/etc/lightdm/lightdm.conf', VALID_CONF, 0o644)
    add('krunnerrc', '/etc/xdg/krunnerrc', '[General]\nFreeFloating=true\n', 0o644)
    add('plasmashell', '/usr/bin/plasmashell', b'#!/bin/sh\nexit 0\n', 0o755)
    add_file(root, '/usr/lib/libfoo.so.6.1.0', b'ELF-data', 0o755)
    (root / 'usr/lib/libfoo.so.6').symlink_to('libfoo.so.6.1.0')
    (pristine / 'libfoo').write_bytes(b'ELF-data')
    entries.append({'id': 'libfoo', 'path': '/usr/lib/libfoo.so.6.1.0',
                    'sha256': repair.sha256_bytes(b'ELF-data'), 'size': len(b'ELF-data'), 'mode': 0o755,
                    'restore': True, 'link': {'path': '/usr/lib/libfoo.so.6', 'target': 'libfoo.so.6.1.0'}})
    add_file(root, '/usr/lib/systemd/system/lightdm.service', '[Unit]\n', 0o644)
    (root / 'etc/systemd/system').mkdir(parents=True, exist_ok=True)
    (root / 'etc/systemd/system/display-manager.service').symlink_to('/usr/lib/systemd/system/lightdm.service')
    if mutate:
        mutate(root, share, entries)
    (share / 'baseline.json').write_text(json.dumps({'schema': 1, 'files': entries}))
    return root, share, state, repair.load_baseline(share)


def issue_report(issues):
    return {'issues': issues}


class BaselineTests(unittest.TestCase):
    def test_load_baseline_rejects_bad_paths_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            share = Path(tmp)
            data = {'schema': 1, 'files': []}
            good = {'id': 'krunnerrc', 'path': '/etc/xdg/krunnerrc', 'sha256': 'a' * 64,
                    'size': 1, 'mode': 0o644, 'restore': True}
            for files, message in [
                ([dict(good, path='/home/user/.bashrc')], 'protected'),
                ([dict(good), dict(good)], 'duplicate'),
                ([dict(good, sha256='xyz')], 'invalid'),
                ([dict(good, path='/etc/xdg/../krunnerrc')], 'normalized'),
            ]:
                data['files'] = files
                (share / 'baseline.json').write_text(json.dumps(data))
                with self.assertRaises(repair.RepairError) as caught:
                    repair.load_baseline(share)
                self.assertIn(message, str(caught.exception).lower())

    def test_missing_baseline_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(repair.RepairError):
                repair.load_baseline(Path(tmp))


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root, self.share, self.state, self.baseline = make_store(self.tmp.name)

    def check(self, offline=True, runner=subprocess.run):
        return repair.collect_issues(root=self.root, share=self.share, baseline=self.baseline,
                                     offline=offline, runner=runner)

    def test_clean_store_has_no_issues(self):
        self.assertEqual(self.check(), [])

    def test_missing_modified_and_broken_symlink(self):
        (self.root / 'etc/lightdm/lightdm.conf').unlink()
        add_file(self.root, '/etc/xdg/krunnerrc', '[General]\nFreeFloating=false\n')
        (self.root / 'usr/lib/libfoo.so.6').unlink()
        add_file(self.root, 'usr/lib/libfoo.so.6', b'not a link')
        issues = {item['code'] + ':' + item.get('file', '') for item in self.check()}
        self.assertIn('missing_file:lightdm_conf', issues)
        self.assertIn('modified_file:krunnerrc', issues)
        self.assertIn('modified_file:libfoo', issues)

    def test_unreadable_paths_are_skipped_for_non_root_checks(self):
        real_probe = repair._probe_path
        target = str(self.root / 'etc/lightdm/lightdm.conf')

        def probe(path):
            if str(path) == target:
                return 'unreadable'
            return real_probe(path)

        with mock.patch.object(repair, '_probe_path', side_effect=probe):
            self.assertEqual(self.check(), [])

    def test_unreadable_file_digest_is_skipped(self):
        real_hash = repair.sha256_file

        def hashed(path):
            if str(path).endswith('/etc/xdg/krunnerrc'):
                raise PermissionError(13, 'Permission denied', str(path))
            return real_hash(path)

        with mock.patch.object(repair, 'sha256_file', side_effect=hashed):
            self.assertEqual(self.check(), [])

    def test_probe_path_states(self):
        present = self.root / 'etc/lightdm/lightdm.conf'
        self.assertEqual(repair._probe_path(present), 'present')
        self.assertEqual(repair._probe_path(self.root / 'etc/does-not-exist'), 'missing')
        with mock.patch.object(repair.os, 'lstat', side_effect=PermissionError(13, 'denied')):
            self.assertEqual(repair._probe_path(present), 'unreadable')

    def test_invalid_config_is_detected_even_when_digest_matches(self):
        def mutate(root, share, entries):
            bad = '[Broken]\nvalue=1\n'
            add_file(root, '/etc/lightdm/lightdm.conf', bad)
            (share / 'pristine/lightdm_conf').write_bytes(bad.encode())
            for entry in entries:
                if entry['id'] == 'lightdm_conf':
                    entry.update(sha256=repair.sha256_bytes(bad.encode()), size=len(bad))
        self.tmp.cleanup()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root, self.share, self.state, self.baseline = make_store(self.tmp.name, mutate)
        issues = self.check()
        self.assertEqual([(i['code'], i['file']) for i in issues], [('invalid_config', 'lightdm_conf')])
        self.assertIn('Seat', issues[0]['detail'])

    def test_display_manager_alias_is_checked(self):
        link = self.root / 'etc/systemd/system/display-manager.service'
        link.unlink()
        self.assertEqual([i['code'] for i in self.check()], ['display_manager_link'])
        link.symlink_to('../../../usr/lib/systemd/system/lightdm.service')
        self.assertEqual(self.check(), [])

    def test_failed_units_and_own_units_are_filtered(self):
        def runner(argv, **kwargs):
            if '--failed' in argv:
                return Result(0, 'lightdm.service loaded failed failed Aether graphical login\n'
                                 'sshd.service loaded failed failed OpenSSH\n'
                                 'aether-repair.service loaded failed failed own unit\n')
            if 'is-active' in argv:
                return Result(3, 'inactive\n')
            return Result(0)

        issues = self.check(offline=False, runner=runner)
        self.assertEqual([(i['code'], i.get('unit')) for i in issues], [('failed_unit', 'lightdm.service')])

    def test_inactive_lightdm_is_detected(self):
        def runner(argv, **kwargs):
            if '--failed' in argv:
                return Result(0, '')
            if 'is-active' in argv:
                return Result(3, 'inactive\n')
            return Result(0)

        issues = self.check(offline=False, runner=runner)
        self.assertEqual([(i['code'], i.get('unit')) for i in issues], [('service_inactive', 'lightdm.service')])

    def test_systemd_unavailable_is_not_an_issue(self):
        def runner(argv, **kwargs):
            raise FileNotFoundError('systemctl is absent')

        self.assertEqual(self.check(offline=False, runner=runner), [])

    def test_package_audit_and_unfixable_issues_are_dropped(self):
        add_file(self.root, '/usr/bin/dpkg', b'#!/bin/sh\n', 0o755)
        add_file(self.root, '/var/lib/dpkg/status', 'Package: x\n', 0o644)
        add_file(self.root, '/boot/vmlinuz-6.18.54-test', b'kernel', 0o644)
        calls = []

        def runner(argv, **kwargs):
            calls.append(list(argv))
            if argv[0].endswith('/usr/bin/dpkg') and '--audit' in argv:
                return Result(0, 'The following packages have been unpacked but not yet configured.\n')
            if '--failed' in argv:
                return Result(0, 'sshd.service loaded failed failed OpenSSH\n')
            if 'is-active' in argv:
                return Result(0, 'active\n')
            return Result(0)

        issues = self.check(offline=False, runner=runner)
        self.assertEqual([item['code'] for item in issues], ['package_audit'])
        self.assertFalse(any('--verify' in argv for argv in calls))
        plan = repair.fallback_plan(issue_report(issues), self.baseline, root=self.root)
        self.assertIn({'action': 'finish_package_setup'}, plan)

    def test_non_restorable_file_issue_is_dropped(self):
        for entry in self.baseline['files']:
            if entry['id'] == 'krunnerrc':
                entry['restore'] = False
        (self.root / 'etc/xdg/krunnerrc').unlink()
        self.assertEqual(self.check(), [])

    def test_missing_initramfs_is_detected_and_planned(self):
        add_file(self.root, '/boot/vmlinuz-6.18.54-test', b'kernel', 0o644)
        add_file(self.root, '/usr/bin/aether-mkinitramfs', b'#!/bin/sh\n', 0o755)
        issues = self.check()
        self.assertEqual([(i['code'], i['kernel']) for i in issues], [('missing_initramfs', '6.18.54-test')])
        plan = repair.fallback_plan(issue_report(issues), self.baseline, root=self.root)
        self.assertEqual(plan, [{'action': 'rebuild_initramfs'}])

        calls = []

        def runner(argv, **kwargs):
            calls.append(list(argv))
            add_file(self.root, '/boot/initramfs-6.18.54-test.img', b'image')
            return Result(0)

        results = repair.apply_actions(plan, issue_report(issues), self.baseline, root=self.root,
                                       share=self.share, runner=runner)
        self.assertEqual(results[0]['status'], 'ok')
        self.assertEqual(calls, [['/usr/bin/aether-mkinitramfs', '/boot/initramfs-6.18.54-test.img']])


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root, self.share, self.state, self.baseline = make_store(self.tmp.name)
        self.missing = {'code': 'missing_file', 'severity': 'high', 'file': 'lightdm_conf',
                        'path': '/etc/lightdm/lightdm.conf', 'detail': 'file is missing'}

    def test_response_schema_limits_actions_to_report(self):
        schema = repair.response_schema(issue_report([self.missing]), self.baseline)
        variants = schema['properties']['actions']['items']['anyOf']
        self.assertEqual([v['properties']['action']['enum'] for v in variants], [['restore_file']])
        self.assertEqual(variants[0]['properties']['file']['enum'], ['lightdm_conf'])
        self.assertTrue(schema['additionalProperties'] is False)
        report = issue_report([self.missing, {'code': 'display_manager_link'}])
        variants = repair.response_schema(report, self.baseline)['properties']['actions']['items']['anyOf']
        self.assertEqual([v['properties']['action']['enum'][0] for v in variants],
                         ['restore_file', 'enable_display_manager'])

    def test_valid_plan_is_accepted(self):
        plan, errors = repair.validate_plan(
            {'diagnosis': 'LightDM config is missing.',
             'actions': [{'action': 'restore_file', 'file': 'lightdm_conf'}]},
            issue_report([self.missing]), self.baseline)
        self.assertEqual(errors, [])
        self.assertEqual(plan, [{'action': 'restore_file', 'file': 'lightdm_conf'}])

    def test_invalid_plans_are_rejected(self):
        report = issue_report([self.missing])
        cases = [
            {'diagnosis': 'x', 'actions': [{'action': 'run_shell', 'command': 'rm -rf /'}]},
            {'diagnosis': 'x', 'actions': [{'action': 'restore_file', 'file': 'sudoers_admin'}]},
            {'diagnosis': 'x', 'actions': [{'action': 'restore_file', 'file': 'krunnerrc'}]},
            {'diagnosis': 'x', 'actions': [{'action': 'restart_service', 'unit': 'sshd.service'}]},
            {'diagnosis': 'x', 'actions': [{'action': 'restore_file'}]},
            {'diagnosis': 'x', 'actions': [{'action': 'restart_service', 'unit': 'lightdm.service'}]},
            {'diagnosis': 'x', 'actions': [{'action': 'enable_display_manager'}]},
            {'diagnosis': 'x', 'actions': [{'action': 'restore_file', 'file': 'lightdm_conf'}] * 7},
            {'diagnosis': 'x' * 401, 'actions': [{'action': 'restore_file', 'file': 'lightdm_conf'}]},
        ]
        for value in cases:
            plan, errors = repair.validate_plan(value, report, self.baseline)
            self.assertIsNone(plan, value)
            self.assertTrue(errors, value)

    def test_extra_fields_are_ignored_and_actions_are_normalized(self):
        report = issue_report([self.missing])
        plan, errors = repair.validate_plan(
            {'diagnosis': 'Missing.', 'rules': 'echo', 'confidence': 0.9,
             'actions': [{'action': 'restore_file', 'file': 'lightdm_conf',
                          'description': 'echo', 'params': {'file': 'other'}}]},
            report, self.baseline)
        self.assertEqual(errors, [])
        self.assertEqual(plan, [{'action': 'restore_file', 'file': 'lightdm_conf'}])

    def test_restart_service_requires_reported_unit(self):
        report = issue_report([{'code': 'failed_unit', 'severity': 'high', 'unit': 'lightdm.service'}])
        plan, errors = repair.validate_plan(
            {'diagnosis': 'x', 'actions': [{'action': 'restart_service', 'unit': 'lightdm.service'}]},
            report, self.baseline)
        self.assertEqual(errors, [])
        self.assertEqual(plan, [{'action': 'restart_service', 'unit': 'lightdm.service'}])

    def test_fallback_order_and_deduplication(self):
        issues = [
            {'code': 'failed_unit', 'severity': 'high', 'unit': 'lightdm.service'},
            {'code': 'failed_unit', 'severity': 'high', 'unit': 'weird.service'},
            {'code': 'modified_file', 'severity': 'high', 'file': 'plasmashell'},
            {'code': 'missing_file', 'severity': 'high', 'file': 'lightdm_conf'},
            {'code': 'display_manager_link', 'severity': 'high'},
            {'code': 'missing_file', 'severity': 'high', 'file': 'lightdm_conf'},
        ]
        plan = repair.fallback_plan(issue_report(issues), self.baseline, root=self.root)
        self.assertEqual(plan, [
            {'action': 'enable_display_manager'},
            {'action': 'restore_file', 'file': 'lightdm_conf'},
            {'action': 'restore_file', 'file': 'plasmashell'},
            {'action': 'restart_service', 'unit': 'lightdm.service'},
        ])

    def test_choose_plan_accepts_model_json_and_handles_failure(self):
        report = issue_report([self.missing])
        valid = '{"diagnosis":"Missing config.","actions":[{"action":"restore_file","file":"lightdm_conf"}]}'
        chosen = repair.choose_plan(report, self.baseline, root=self.root, ai_ask=lambda messages: valid)
        self.assertEqual(chosen['planner'], 'ai')
        self.assertEqual(chosen['actions'], [{'action': 'restore_file', 'file': 'lightdm_conf'}])
        self.assertTrue(chosen['ai']['used'])

        fenced = '```json\n' + valid + '\n```'
        chosen = repair.choose_plan(report, self.baseline, root=self.root, ai_ask=lambda messages: fenced)
        self.assertEqual(chosen['planner'], 'ai')

        rejected = repair.choose_plan(report, self.baseline, root=self.root,
                                      ai_ask=lambda messages: '{"diagnosis":"x","actions":[{"action":"shell"}]}')
        self.assertEqual(rejected['planner'], 'rules')
        self.assertEqual(rejected['actions'], [{'action': 'restore_file', 'file': 'lightdm_conf'}])
        self.assertIn('unknown action', rejected['ai']['error'])

        empty = repair.choose_plan(report, self.baseline, root=self.root,
                                   ai_ask=lambda messages: '{"diagnosis":"No fix.","actions":[]}')
        self.assertEqual(empty['planner'], 'rules')
        self.assertIn('proposed no action', empty['ai']['error'])

        def unavailable(messages):
            raise repair.AIUnavailable('no socket')

        fallback = repair.choose_plan(report, self.baseline, root=self.root, ai_ask=unavailable)
        self.assertEqual(fallback['planner'], 'rules')
        self.assertIn('no socket', fallback['ai']['error'])

        no_ai = repair.choose_plan(report, self.baseline, root=self.root, allow_ai=False)
        self.assertEqual(no_ai['planner'], 'rules')
        self.assertFalse(no_ai['ai']['attempted'])

    def test_ai_messages_exclude_extra_fields_and_are_bounded(self):
        issues = [dict(self.missing, secret='/home/private/notes.txt', detail='bad\nvalue'),
                  {'code': 'failed_unit', 'unit': 'lightdm.service'}]
        messages = repair.build_ai_messages(issue_report(issues), self.baseline)
        self.assertEqual(len(messages), 2)
        content = '\n'.join(item['content'] for item in messages)
        self.assertNotIn('/home/private', content)
        self.assertIn('restore_file', content)
        self.assertNotIn('secret', content)
        self.assertLess(len(content), 12000)
        payload = json.loads(messages[1]['content'])
        allowed = {item['action']: item for item in payload['allowed_actions']}
        self.assertEqual(allowed['restore_file']['fields']['file'], ['lightdm_conf'])
        self.assertEqual(allowed['restart_service']['fields']['unit'], ['lightdm.service'])
        self.assertNotIn('enable_display_manager', allowed)

    def test_model_json_extraction(self):
        self.assertEqual(repair.extract_model_json('text {"a":1} tail'), {'a': 1})
        self.assertEqual(repair.extract_model_json('```json\n{"a":2}\n```'), {'a': 2})
        with self.assertRaises(ValueError):
            repair.extract_model_json('no json here')
        with self.assertRaises(ValueError):
            repair.extract_model_json('x' * (repair.MAX_AI_REPLY + 1))


class RepairRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root, self.share, self.state, self.baseline = make_store(self.tmp.name)
        self.disabled = Path(self.tmp.name) / 'disabled'
        self.restore = Path(self.tmp.name) / 'restore'

    def run_repair(self, **kwargs):
        options = dict(root=self.root, share=self.share, state=self.state, disabled=self.disabled,
                       offline=True, runner=subprocess.run, restore_state=self.restore)
        options.update(kwargs)
        return repair.run_repair(**options)

    def test_ai_plan_then_rule_safety_net_repairs_everything(self):
        (self.root / 'etc/lightdm/lightdm.conf').unlink()
        add_file(self.root, '/etc/xdg/krunnerrc', 'broken content\n')
        seen = []

        def ask(messages):
            seen.append(messages)
            return json.dumps({'diagnosis': 'The LightDM configuration is missing.',
                               'actions': [{'action': 'restore_file', 'file': 'lightdm_conf'}]})

        status = self.run_repair(trigger='manual', allow_ai=True, ai_ask=ask)
        self.assertEqual(status['outcome'], 'repaired')
        self.assertEqual(status['planner'], 'ai')
        self.assertEqual(status['diagnosis'], 'The LightDM configuration is missing.')
        self.assertEqual(len(seen), 1)
        self.assertEqual([(a['action'], a['params'].get('file'), a['status'], a['source']) for a in status['actions']],
                         [('restore_file', 'lightdm_conf', 'ok', 'ai'),
                          ('restore_file', 'krunnerrc', 'ok', 'rules')])
        self.assertEqual(status['issues_after'], [])
        self.assertTrue(status['notify'])
        self.assertEqual((self.root / 'etc/lightdm/lightdm.conf').read_text(), VALID_CONF)
        self.assertEqual((self.root / 'etc/xdg/krunnerrc').read_text(), '[General]\nFreeFloating=true\n')
        last = self.state / 'last-run.json'
        self.assertTrue(last.is_file())
        self.assertEqual(last.stat().st_mode & 0o777, 0o644)
        self.assertEqual((self.state / 'history.jsonl').stat().st_mode & 0o777, 0o600)
        self.assertIn('Aether repaired 2 problems automatically.',
                      json.loads(last.read_text())['summary'])

    def test_rule_plan_repairs_without_ai(self):
        (self.root / 'etc/lightdm/lightdm.conf').unlink()
        status = self.run_repair(trigger='manual', allow_ai=False)
        self.assertEqual(status['outcome'], 'repaired')
        self.assertEqual(status['planner'], 'rules')
        self.assertFalse(status['ai']['attempted'])
        self.assertEqual((self.root / 'etc/lightdm/lightdm.conf').read_text(), VALID_CONF)

    def test_tampered_repair_store_is_refused(self):
        (self.root / 'etc/xdg/krunnerrc').write_text('damaged\n')
        (self.share / 'pristine/krunnerrc').write_text('tampered\n')
        status = self.run_repair(trigger='manual', allow_ai=False)
        self.assertEqual(status['outcome'], 'needs_attention')
        self.assertEqual(status['actions'][0]['status'], 'failed')
        self.assertIn('verification', status['actions'][0]['detail'])
        self.assertEqual((self.root / 'etc/xdg/krunnerrc').read_text(), 'damaged\n')
        self.assertFalse(status['notify'])

    def test_symlink_library_and_file_are_restored(self):
        (self.root / 'usr/lib/libfoo.so.6').unlink()
        (self.root / 'usr/lib/libfoo.so.6.1.0').unlink()
        status = self.run_repair(trigger='manual', allow_ai=False)
        self.assertEqual(status['outcome'], 'repaired')
        link = self.root / 'usr/lib/libfoo.so.6'
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), 'libfoo.so.6.1.0')
        self.assertEqual((self.root / 'usr/lib/libfoo.so.6.1.0').read_bytes(), b'ELF-data')
        self.assertEqual((self.root / 'usr/lib/libfoo.so.6.1.0').stat().st_mode & 0o777, 0o755)

    def test_healthy_run_records_status(self):
        status = self.run_repair(trigger='manual')
        self.assertEqual(status['outcome'], 'healthy')
        self.assertEqual(status['summary'], 'No problems were found.')
        self.assertEqual(status['planner'], 'none')
        self.assertEqual(status['actions'], [])
        record = json.loads((self.state / 'last-run.json').read_text())
        self.assertEqual(record['outcome'], 'healthy')
        self.assertEqual(record['summary'], 'No problems were found.')
        self.assertEqual(record['summary'], status['summary'])
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.state / 'last-run.json').stat().st_mode & 0o777, 0o644)

    def test_disabled_and_cooldown_modes(self):
        self.disabled.write_text('')
        status = self.run_repair(trigger='auto')
        self.assertEqual(status['outcome'], 'disabled')
        self.assertFalse((self.state / 'last-run.json').exists())
        self.disabled.unlink()

        self.state.mkdir(parents=True)
        (self.state / 'last-run.json').write_text(json.dumps(
            {'trigger': 'auto', 'time_epoch': int(repair.time.time()) - 10}))
        (self.root / 'etc/lightdm/lightdm.conf').unlink()
        skipped = self.run_repair(trigger='auto')
        self.assertTrue(skipped.get('skipped'))
        self.assertFalse((self.root / 'etc/lightdm/lightdm.conf').exists())
        forced = self.run_repair(trigger='auto', force=True, allow_ai=False)
        self.assertEqual(forced['outcome'], 'repaired')
        self.assertTrue((self.root / 'etc/lightdm/lightdm.conf').exists())

    def test_dry_run_changes_nothing(self):
        (self.root / 'etc/lightdm/lightdm.conf').unlink()
        status = self.run_repair(trigger='manual', allow_ai=False, dry_run=True)
        self.assertEqual(status['outcome'], 'planned')
        self.assertEqual(status['actions'][0]['status'], 'planned')
        self.assertFalse((self.root / 'etc/lightdm/lightdm.conf').exists())
        self.assertFalse((self.state / 'last-run.json').exists())

    def test_cli_check_and_status(self):
        env = dict(os.environ, AETHER_REPAIR_ROOT=str(self.root), AETHER_REPAIR_SHARE=str(self.share),
                   AETHER_REPAIR_STATE=str(self.state), AETHER_REPAIR_DISABLED=str(self.disabled),
                   AETHER_REPAIR_RESTORE_STATE=str(self.restore))
        script = str(Path(repair.__file__).resolve())
        run = subprocess.run([sys.executable, script, 'check', '--offline', '--json'],
                             env=env, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(json.loads(run.stdout)['healthy'])
        (self.root / 'etc/xdg/krunnerrc').unlink()
        run = subprocess.run([sys.executable, script, 'check', '--offline', '--json'],
                             env=env, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        report = json.loads(run.stdout)
        self.assertEqual(report['issues'][0]['code'], 'missing_file')
        run = subprocess.run([sys.executable, script, 'status', '--json'], env=env,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0)


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root, self.share, self.state, self.baseline = make_store(self.tmp.name)
        self.restore = Path(self.tmp.name) / 'restore'
        self.missing = {'code': 'missing_file', 'severity': 'high', 'file': 'krunnerrc',
                        'path': '/etc/xdg/krunnerrc', 'detail': 'file is missing'}

    def snapshot(self, reason='manual', healthy=True, note=''):
        return repair.create_restore_point(root=self.root, share=self.share, restore_state=self.restore,
                                           baseline=self.baseline, reason=reason, healthy=healthy, note=note)

    def report(self, issues, points):
        return {'issues': issues, 'restore_points': [repair.point_summary(point) for point in points]}

    def test_snapshot_records_all_files_and_stores_only_changes(self):
        point = self.snapshot()
        loaded = repair.load_restore_point(self.restore, point['id'], self.baseline)
        self.assertEqual(len(loaded['entries']), len(self.baseline['files']))
        self.assertFalse(any(entry['stored'] for entry in loaded['entries']))
        directory = self.restore / point['id']
        self.assertEqual((directory / 'manifest.json').stat().st_mode & 0o777, 0o644)
        self.assertEqual((directory / 'files').stat().st_mode & 0o777, 0o700)
        self.assertEqual(repair.point_summary(loaded)['stored'], 0)

        add_file(self.root, '/etc/xdg/krunnerrc', 'changed by an application\n')
        changed = self.snapshot(reason='healthy', healthy=False)
        loaded = repair.load_restore_point(self.restore, changed['id'], self.baseline)
        entry = next(item for item in loaded['entries'] if item['id'] == 'krunnerrc')
        self.assertTrue(entry['stored'])
        self.assertEqual((self.restore / changed['id'] / 'files' / 'krunnerrc').read_bytes(),
                         b'changed by an application\n')
        self.assertEqual((self.restore / changed['id'] / 'files' / 'krunnerrc').stat().st_mode & 0o777, 0o600)
        other = next(item for item in loaded['entries'] if item['id'] == 'lightdm_conf')
        self.assertFalse(other['stored'])

    def test_tampered_restore_point_is_refused(self):
        add_file(self.root, '/etc/xdg/krunnerrc', 'saved state\n')
        point = self.snapshot(healthy=False)
        add_file(self.root, '/etc/xdg/krunnerrc', 'current damage\n')
        report = self.report([{'code': 'modified_file', 'severity': 'high', 'file': 'krunnerrc'}],
                             [repair.load_restore_point(self.restore, point['id'], self.baseline)])
        (self.restore / point['id'] / 'files' / 'krunnerrc').write_bytes(b'tampered\n')
        results = repair.apply_actions([{'action': 'restore_point', 'point': point['id']}], report,
                                       self.baseline, root=self.root, share=self.share,
                                       restore_state=self.restore)
        self.assertEqual(results[0]['status'], 'failed')
        self.assertIn('verification', results[0]['detail'])
        self.assertEqual((self.root / 'etc/xdg/krunnerrc').read_text(), 'current damage\n')

        manifest = self.restore / point['id'] / 'manifest.json'
        value = json.loads(manifest.read_text())
        value['fingerprint'] = '0' * 64
        manifest.write_text(json.dumps(value))
        with self.assertRaises(repair.RepairError) as caught:
            repair.load_restore_point(self.restore, point['id'], self.baseline)
        self.assertIn('integrity', str(caught.exception).lower())

    def test_explicit_restore_point_restores_files_and_symlink(self):
        point = self.snapshot()
        (self.root / 'etc/lightdm/lightdm.conf').unlink()
        add_file(self.root, '/usr/bin/plasmashell', 'damaged\n')
        (self.root / 'usr/lib/libfoo.so.6').unlink()
        result = repair.run_restore(point=point['id'], root=self.root, share=self.share,
                                    state=self.state, restore_state=self.restore,
                                    offline=True, allow_ai=False)
        self.assertEqual(result['outcome'], 'restored')
        self.assertEqual(result['planner'], 'manual')
        self.assertEqual(result['issues_after'], [])
        self.assertEqual(result['actions'][0]['action'], 'restore_point')
        self.assertEqual(result['actions'][0]['status'], 'ok')
        self.assertEqual(result['actions'][0]['source'], 'manual')
        self.assertTrue(result['restore_point_before'])
        self.assertTrue(result['restore_point_after'])
        self.assertEqual((self.root / 'etc/lightdm/lightdm.conf').read_text(), VALID_CONF)
        self.assertEqual((self.root / 'usr/bin/plasmashell').read_bytes(), b'#!/bin/sh\nexit 0\n')
        link = self.root / 'usr/lib/libfoo.so.6'
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), 'libfoo.so.6.1.0')
        self.assertTrue((self.state / 'last-restore.json').is_file())
        self.assertFalse((self.state / 'last-run.json').exists())
        self.assertEqual((self.state / 'restore-history.jsonl').stat().st_mode & 0o777, 0o600)
        safety = repair.load_restore_point(self.restore, result['restore_point_before'], self.baseline)
        self.assertEqual(safety['reason'], 'before-restore')
        self.assertFalse(safety['healthy'])

    def test_ai_restore_chooses_verified_restore_point(self):
        point = self.snapshot()
        add_file(self.root, '/etc/xdg/krunnerrc', 'broken by a wrong install\n')
        seen = []

        def ask(messages):
            seen.append(messages)
            payload = json.loads(messages[1]['content'])
            return json.dumps({'diagnosis': 'A healthy restore point predates the damaged configuration.',
                               'actions': [{'action': 'restore_point', 'point': point['id']}]})

        result = repair.run_restore(root=self.root, share=self.share, state=self.state,
                                    restore_state=self.restore, offline=True, allow_ai=True, ai_ask=ask)
        self.assertEqual(result['outcome'], 'restored')
        self.assertEqual(result['planner'], 'ai')
        self.assertTrue(result['ai']['used'])
        self.assertEqual(len(seen), 1)
        self.assertIn('Aether Restore', seen[0][0]['content'])
        payload = json.loads(seen[0][1]['content'])
        self.assertEqual(payload['restore_points'][0]['id'], point['id'])
        self.assertTrue(payload['restore_points'][0]['healthy'])
        self.assertEqual(payload['allowed_actions'][0]['action'], 'restore_point')
        self.assertEqual(result['actions'][0]['source'], 'ai')
        self.assertEqual((self.root / 'etc/xdg/krunnerrc').read_text(), '[General]\nFreeFloating=true\n')

    def test_restore_plan_schema_validation_and_fallback(self):
        older = self.snapshot(reason='healthy', healthy=True)
        time.sleep(0.01)
        newer = self.snapshot(reason='before-repair', healthy=False)
        points = repair.list_restore_points(self.restore, self.baseline)
        self.assertEqual([item['id'] for item in points], [newer['id'], older['id']])
        report = self.report([self.missing], points)
        schema = repair.response_schema(report, self.baseline)
        variants = schema['properties']['actions']['items']['anyOf']
        restore_variant = next(v for v in variants if v['properties']['action']['enum'] == ['restore_point'])
        self.assertEqual(restore_variant['properties']['point']['enum'], [newer['id'], older['id']])
        self.assertTrue(restore_variant['additionalProperties'] is False)

        plan, errors = repair.validate_plan(
            {'diagnosis': 'A restore point matches the damage.',
             'actions': [{'action': 'restore_point', 'point': older['id']}]}, report, self.baseline)
        self.assertEqual(errors, [])
        self.assertEqual(plan, [{'action': 'restore_point', 'point': older['id']}])

        plan, errors = repair.validate_plan(
            {'diagnosis': 'Restore and replace one file.',
             'actions': [{'action': 'restore_file', 'file': 'krunnerrc'},
                         {'action': 'restore_point', 'point': older['id']}]}, report, self.baseline)
        self.assertEqual(errors, [])
        self.assertEqual(plan, [{'action': 'restore_point', 'point': older['id']}])

        for actions in ([{'action': 'restore_point', 'point': '20261231T120000123456-deadbeef'}],
                        [{'action': 'restore_point', 'point': older['id']},
                         {'action': 'restore_point', 'point': newer['id']}]):
            plan, errors = repair.validate_plan({'diagnosis': 'x', 'actions': actions}, report, self.baseline)
            self.assertIsNone(plan)
            self.assertTrue(errors)

        messages = repair.build_ai_messages(report, self.baseline)
        self.assertEqual(messages[0]['content'], repair.RESTORE_SYSTEM_PROMPT)
        payload = json.loads(messages[1]['content'])
        self.assertEqual([item['id'] for item in payload['restore_points']], [newer['id'], older['id']])
        self.assertEqual([item['healthy'] for item in payload['restore_points']], [False, True])
        allowed = {item['action']: item for item in payload['allowed_actions']}
        self.assertEqual(allowed['restore_point']['fields']['point'], [newer['id'], older['id']])

        private = dict(report, restore_points=[dict(repair.point_summary(points[0]), secret='/home/private')])
        messages = repair.build_ai_messages(private, self.baseline)
        self.assertNotIn('/home/private', messages[1]['content'])
        self.assertNotIn('secret', messages[1]['content'])

        plan = repair.fallback_plan(report, self.baseline, root=self.root)
        self.assertEqual(plan[0], {'action': 'restore_point', 'point': older['id']})
        self.assertNotIn({'action': 'restore_file', 'file': 'krunnerrc'}, plan)
        unhealthy = self.report([self.missing], [points[0]])
        plan = repair.fallback_plan(unhealthy, self.baseline, root=self.root)
        self.assertIn({'action': 'restore_file', 'file': 'krunnerrc'}, plan)
        self.assertFalse(any(action['action'] == 'restore_point' for action in plan))

    def test_auto_snapshots_skip_duplicates_and_keep_manual_points(self):
        options = dict(root=self.root, share=self.share, state=self.state,
                       restore_state=self.restore, offline=True, allow_ai=False)
        first = repair.run_repair(**options)
        self.assertEqual(first['outcome'], 'healthy')
        self.assertTrue(first['restore_point_after'])
        second = repair.run_repair(**options)
        self.assertEqual(second['outcome'], 'healthy')
        self.assertIsNone(second['restore_point_after'])
        self.assertEqual(len(repair.list_restore_points(self.restore, self.baseline)), 1)

        add_file(self.root, '/etc/xdg/krunnerrc', 'damaged\n')
        repaired = repair.run_repair(**options)
        self.assertEqual(repaired['outcome'], 'repaired')
        self.assertTrue(repaired['restore_point_before'])
        self.assertTrue(repaired['restore_point_after'])
        points = repair.list_restore_points(self.restore, self.baseline)
        self.assertEqual({point['reason'] for point in points},
                         {'healthy', 'before-repair', 'after-repair'})

        manual = self.snapshot(reason='manual', healthy=True)
        for index in range(7):
            time.sleep(0.01)
            self.snapshot(reason='healthy', healthy=True)
        points = repair.list_restore_points(self.restore, self.baseline)
        ids = [point['id'] for point in points]
        self.assertIn(manual['id'], ids)
        automatic = [point for point in points if point['reason'] != 'manual']
        self.assertEqual(len(automatic), repair.KEEP_AUTO_POINTS)

    def test_restore_without_points_and_dry_run(self):
        add_file(self.root, '/etc/xdg/krunnerrc', 'damaged\n')
        options = dict(root=self.root, share=self.share, state=self.state,
                       restore_state=self.restore, offline=True, allow_ai=False)
        planned = repair.run_restore(dry_run=True, **options)
        self.assertEqual(planned['outcome'], 'planned')
        self.assertEqual(planned['actions'][0]['action'], 'restore_file')
        self.assertEqual((self.root / 'etc/xdg/krunnerrc').read_text(), 'damaged\n')
        self.assertFalse((self.state / 'last-restore.json').exists())
        result = repair.run_restore(**options)
        self.assertEqual(result['outcome'], 'repaired')
        self.assertEqual(result['planner'], 'rules')
        self.assertEqual((self.root / 'etc/xdg/krunnerrc').read_text(), '[General]\nFreeFloating=true\n')

        point = self.snapshot()
        add_file(self.root, '/etc/xdg/krunnerrc', 'damaged again\n')
        before = sorted(path.name for path in self.restore.iterdir())
        planned = repair.run_restore(point=point['id'], dry_run=True, **options)
        self.assertEqual(planned['outcome'], 'planned')
        self.assertEqual(planned['actions'][0]['status'], 'planned')
        self.assertEqual(sorted(path.name for path in self.restore.iterdir()), before)
        self.assertEqual((self.root / 'etc/xdg/krunnerrc').read_text(), 'damaged again\n')

    def test_cli_snapshot_list_and_restore(self):
        env = dict(os.environ, AETHER_REPAIR_ROOT=str(self.root), AETHER_REPAIR_SHARE=str(self.share),
                   AETHER_REPAIR_STATE=str(self.state), AETHER_REPAIR_RESTORE_STATE=str(self.restore),
                   AETHER_REPAIR_DISABLED=str(Path(self.tmp.name) / 'disabled'))
        output = io.StringIO()
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(repair.os, 'geteuid', return_value=0), \
                mock.patch.object(repair.os, 'chown', lambda *args, **kwargs: None), \
                contextlib.redirect_stdout(output):
            self.assertEqual(repair.main(['snapshot', '--offline', '--json']), 0)
            point = json.loads(output.getvalue())
            self.assertEqual(point['reason'], 'manual')
            add_file(self.root, '/etc/xdg/krunnerrc', 'wrong package config\n')
            output = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(output):
            self.assertEqual(repair.main(['restore', '--list', '--json']), 0)
            listing = json.loads(output.getvalue())
            self.assertEqual(listing[0]['id'], point['id'])
            output = io.StringIO()
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(repair.os, 'geteuid', return_value=0), \
                mock.patch.object(repair.os, 'chown', lambda *args, **kwargs: None), \
                contextlib.redirect_stdout(output):
            self.assertEqual(repair.main(['restore', '--point', point['id'], '--no-ai', '--offline', '--json']), 0)
            result = json.loads(output.getvalue())
        self.assertEqual(result['outcome'], 'restored')
        self.assertEqual((self.root / 'etc/xdg/krunnerrc').read_text(), '[General]\nFreeFloating=true\n')


class RestoreUITests(unittest.TestCase):
    POINT = {'id': '20261231T091012752511-74cd16b9', 'created': '2026-12-31T09:10:12Z',
             'reason': 'manual', 'healthy': True, 'files': 4, 'stored': 0}

    def test_ui_assets_match_the_repair_commands(self):
        folder = Path(repair.__file__).resolve().parent
        desktop = (folder / 'org.aether.Restore.desktop').read_text(encoding='utf-8')
        self.assertIn('Name=Aether Restore', desktop)
        self.assertIn('Exec=/usr/bin/aether-restore-ui', desktop)
        self.assertIn('Terminal=false', desktop)
        policy = ElementTree.fromstring((folder / 'org.aether.repair.policy').read_text(encoding='utf-8'))
        action = policy.find('action')
        self.assertEqual(action.get('id'), 'org.aether.repair.manage')
        self.assertEqual(action.find('defaults/allow_active').text, 'yes')
        annotation = action.find('annotate')
        self.assertEqual(annotation.get('key'), 'org.freedesktop.policykit.exec.path')
        self.assertEqual(annotation.text, '/usr/bin/aether-repair')
        source = (folder / 'aether-restore-ui').read_text(encoding='utf-8')
        compile(source, str(folder / 'aether-restore-ui'), 'exec')

    def test_ui_create_confirms_and_runs_snapshot(self):
        calls = []
        dialogs = []
        shown = []

        def fake_run(argv, timeout):
            calls.append((argv, timeout))
            return Result(0, 'Restore point 20261231T091012752511-74cd16b9 created: 4 files, 0 stored copies, 0 bytes.\n')

        def fake_kdialog(*args):
            dialogs.append(args)
            if '--textbox' in args:
                shown.append(Path(args[args.index('--textbox') + 1]).read_text(encoding='utf-8'))
            return Result(0)

        with mock.patch.object(restore_ui, 'kdialog', side_effect=fake_kdialog), \
                mock.patch.object(restore_ui, 'run', side_effect=fake_run):
            restore_ui.create_point()
        self.assertEqual([item[0] for item in calls],
                         [[restore_ui.PKEXEC, restore_ui.REPAIR, 'snapshot']])
        self.assertTrue(any('Create a restore point now?' in item for item in dialogs[0]))
        self.assertIn('Restore point 20261231T091012752511-74cd16b9 created', shown[0])

    def test_ui_ai_restore_requires_confirmation_and_uses_restore(self):
        with mock.patch.object(restore_ui, 'kdialog', return_value=Result(1)), \
                mock.patch.object(restore_ui, 'run') as runner:
            restore_ui.restore_with_ai()
        runner.assert_not_called()

        calls = []
        dialogs = []
        shown = []

        def fake_run(argv, timeout):
            calls.append(argv)
            return Result(0, 'Aether restored system files from a verified restore point.\n')

        def fake_kdialog(*args):
            dialogs.append(args)
            if '--textbox' in args:
                shown.append(Path(args[args.index('--textbox') + 1]).read_text(encoding='utf-8'))
            return Result(0)

        with mock.patch.object(restore_ui, 'kdialog', side_effect=fake_kdialog), \
                mock.patch.object(restore_ui, 'run', side_effect=fake_run):
            restore_ui.restore_with_ai()
        self.assertEqual(calls, [[restore_ui.PKEXEC, restore_ui.REPAIR, 'restore']])
        self.assertIn('local AI planner', dialogs[0][-1])
        self.assertIn('Aether restored system files', shown[0])

    def test_ui_saved_point_lists_selects_and_restores(self):
        calls = []
        dialogs = []
        shown = []

        def fake_run(argv, timeout):
            calls.append(argv)
            if argv == [restore_ui.REPAIR, 'restore', '--list', '--json']:
                return Result(0, json.dumps([self.POINT]))
            return Result(0, 'Aether restored system files from a verified restore point.\n')

        def fake_kdialog(*args):
            dialogs.append(args)
            if '--menu' in args:
                return Result(0, self.POINT['id'] + '\n')
            if '--textbox' in args:
                shown.append(Path(args[args.index('--textbox') + 1]).read_text(encoding='utf-8'))
            return Result(0)

        with mock.patch.object(restore_ui, 'kdialog', side_effect=fake_kdialog), \
                mock.patch.object(restore_ui, 'run', side_effect=fake_run):
            restore_ui.restore_saved_point()
        self.assertEqual(calls[0], [restore_ui.REPAIR, 'restore', '--list', '--json'])
        self.assertEqual(calls[1], [restore_ui.PKEXEC, restore_ui.REPAIR, 'restore',
                                    '--point', self.POINT['id']])
        menu = next(item for item in dialogs if '--menu' in item)
        self.assertIn('2026-12-31 09:10:12 UTC - manual - healthy', menu)
        confirmation = next(item for item in dialogs if '--warningyesno' in item)
        self.assertIn(self.POINT['id'], confirmation[-1])
        self.assertIn('A safety restore point is saved first.', confirmation[-1])
        self.assertIn('Aether restored system files', shown[0])

    def test_ui_filters_points_and_reports_errors(self):
        with mock.patch.object(restore_ui, 'run',
                               return_value=Result(0, json.dumps([{'id': 'bad'}, self.POINT, 'junk']))):
            points, error = restore_ui.load_points()
        self.assertIsNone(error)
        self.assertEqual([item['id'] for item in points], [self.POINT['id']])

        errors = []
        with mock.patch.object(restore_ui, 'run', return_value=Result(0, '[]')), \
                mock.patch.object(restore_ui, 'complain', side_effect=errors.append):
            restore_ui.restore_saved_point()
        self.assertIn('No restore points are recorded', errors[0])

        errors = []
        with mock.patch.object(restore_ui, 'complain', side_effect=errors.append):
            self.assertIsNone(restore_ui.finish(Result(1, '', 'Not authorized')))
        self.assertIn('Not authorized', errors[0])


class GatewayTests(unittest.TestCase):
    def test_request_validation(self):
        schema = {'type': 'object', 'properties': {'diagnosis': {'type': 'string'}}}
        messages, tokens, fmt = ai_gateway.validate_request(json.dumps({
            'messages': [{'role': 'system', 'content': 'plan'},
                         {'role': 'user', 'content': '{"issues":[]}'}], 'max_tokens': 50,
            'response_format': {'type': 'json_schema', 'json_schema':
                                {'name': 'plan', 'strict': True, 'schema': schema}}}).encode())
        self.assertEqual(len(messages), 2)
        self.assertEqual(tokens, 50)
        self.assertEqual(fmt['json_schema']['schema'], schema)
        messages, tokens, fmt = ai_gateway.validate_request(json.dumps({
            'messages': [{'role': 'user', 'content': 'x'}]}).encode())
        self.assertIsNone(fmt)
        bad = [
            {'messages': [{'role': 'user', 'content': 'x'}], 'tool': 'shell'},
            {'messages': [{'role': 'tool', 'content': 'x'}]},
            {'messages': [{'role': 'user', 'content': 'x'}], 'max_tokens': 1000},
            {'messages': [{'role': 'user', 'content': 'x'}] * 5},
            {'messages': [{'role': 'user', 'content': 'x' * 13000}]},
            {'messages': [{'role': 'user', 'content': 'x', 'extra': 1}]},
            {'messages': [{'role': 'user', 'content': 'x'}], 'response_format': {'type': 'text'}},
            {'messages': [{'role': 'user', 'content': 'x'}],
             'response_format': {'type': 'json_schema', 'json_schema': {'schema': {'x': 'y' * 13000}}}},
            {'messages': [{'role': 'user', 'content': 'x'}],
             'response_format': {'type': 'json_schema', 'json_schema': {'schema': {}, 'extra': 1}}},
        ]
        for value in bad:
            with self.assertRaises(ValueError):
                ai_gateway.validate_request(json.dumps(value).encode())
        with self.assertRaises(ValueError):
            ai_gateway.validate_request(b'not json')


if __name__ == '__main__':
    unittest.main(verbosity=2)
