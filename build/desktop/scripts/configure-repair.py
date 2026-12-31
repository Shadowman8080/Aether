#!/usr/bin/env python3
"""Install Aether Repair, its local AI planner and its repair store in an offline root.

Runs inside the Aether chroot after the desktop is installed. Files come from
/recipes/repair (the repository's src/repair directory) and from the staged
engine and model under AETHER_REPAIR_AI_DIR (default /run/repair-ai).
"""
from pathlib import Path
import ast
import grp
import hashlib
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys

ROOT = Path('/')
SOURCE = Path('/recipes/repair')
AI_DIR = Path(os.environ.get('AETHER_REPAIR_AI_DIR', '/run/repair-ai'))
SHARE = ROOT / 'usr/share/aether-repair'
PREFIXES = ('/etc/', '/usr/bin/', '/usr/sbin/', '/usr/lib/', '/usr/libexec/',
            '/usr/share/xsessions/', '/usr/share/wayland-sessions/', '/usr/share/xgreeters/')
ID = re.compile(r'[a-z][a-z0-9_]{0,40}\Z')


def fail(message):
    raise SystemExit('configure-repair: ' + message)


def install_file(source, target, mode):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = Path(source).read_bytes().replace(b'\r\n', b'\n')
    target.write_bytes(data)
    target.chmod(mode)
    os.chown(target, 0, 0)


def own_tree(path):
    for current, directories, files in os.walk(path):
        os.chown(current, 0, 0)
        for name in directories + files:
            os.chown(os.path.join(current, name), 0, 0, follow_symlinks=False)


assert any(line in ('ID=aether', 'ID="aether"') for line in Path('/etc/os-release').read_text().splitlines()), 'not an Aether root'
if not (SOURCE / 'aether_repair.py').is_file():
    fail('repair source directory is missing: ' + str(SOURCE))
if not (AI_DIR / 'engine/llama-server').is_file():
    fail('repair engine is missing: run build/desktop/scripts/build-repair-ai.sh first')
model_meta = json.loads((SOURCE / 'model.json').read_text())
model_file = AI_DIR / 'model.gguf'
if not model_file.is_file():
    fail('repair model is missing: ' + str(model_file))
model_data = model_file.read_bytes()
if len(model_data) != model_meta['bytes'] or hashlib.sha256(model_data).hexdigest() != model_meta['sha256']:
    fail('repair model failed verification')
del model_data

# Scripts and supporting data.
repair_script = SOURCE / 'aether_repair.py'
gateway_script = SOURCE / 'ai_gateway.py'
ui_script = SOURCE / 'aether-restore-ui'
for script in (repair_script, gateway_script, ui_script):
    ast.parse(script.read_text(encoding='utf-8'))
install_file(repair_script, ROOT / 'usr/bin/aether-repair', 0o755)
install_file(gateway_script, ROOT / 'opt/aether-repair/ai_gateway.py', 0o755)
install_file(ui_script, ROOT / 'usr/bin/aether-restore-ui', 0o755)
install_file(SOURCE / 'org.aether.Restore.desktop', ROOT / 'usr/share/applications/org.aether.Restore.desktop', 0o644)
install_file(SOURCE / 'org.aether.repair.policy', ROOT / 'usr/share/polkit-1/actions/org.aether.repair.policy', 0o644)
engine_dir = ROOT / 'opt/aether-repair/engine'
if engine_dir.exists():
    shutil.rmtree(engine_dir)
engine_dir.mkdir(parents=True, mode=0o755)
for item in sorted((AI_DIR / 'engine').iterdir()):
    destination = engine_dir / item.name
    if item.is_symlink():
        destination.symlink_to(os.readlink(item))
    else:
        shutil.copy2(item, destination)
own_tree(ROOT / 'opt/aether-repair')
(engine_dir / 'llama-server').chmod(0o755)
model_dir = ROOT / 'usr/share/aether-repair/models'
model_dir.mkdir(parents=True, exist_ok=True, mode=0o755)
shutil.copyfile(model_file, model_dir / 'model.gguf')
(model_dir / 'model.gguf').chmod(0o644)
install_file(SOURCE / 'model.json', SHARE / 'model.json', 0o644)
install_file(SOURCE / 'critical-files.json', SHARE / 'critical-files.json', 0o644)
install_file(SOURCE / 'README.md', ROOT / 'usr/share/doc/aether-repair/README.md', 0o644)
if (SOURCE / 'THIRD-PARTY-NOTICES.md').is_file():
    install_file(SOURCE / 'THIRD-PARTY-NOTICES.md', ROOT / 'usr/share/doc/aether-repair/THIRD-PARTY-NOTICES.md', 0o644)

# Units and user-session notice.
units = ROOT / 'etc/systemd/system'
for name in ('aether-repair.service', 'aether-repair.timer', 'aether-repair-ai.service', 'aether-repair-ai.socket'):
    install_file(SOURCE / name, units / name, 0o644)
autostart = ROOT / 'etc/xdg/autostart/aether-repair-notify.desktop'
install_file(SOURCE / 'aether-repair-notify.desktop', autostart, 0o644)
for unit, target in (('aether-repair.timer', 'timers.target.wants'),
                     ('aether-repair-ai.socket', 'sockets.target.wants')):
    wants = units / target
    wants.mkdir(parents=True, exist_ok=True)
    link = wants / unit
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to('../' + unit)

# The AI gateway runs as a dedicated unprivileged account.
try:
    grp.getgrnam('aether-repair')
except KeyError:
    subprocess.run(['groupadd', '--system', 'aether-repair'], check=True)
try:
    pwd.getpwnam('aether-repair')
except KeyError:
    subprocess.run(['useradd', '--system', '--gid', 'aether-repair', '--home-dir',
                    '/var/lib/aether-repair', '--no-create-home', '--shell', '/usr/bin/false',
                    'aether-repair'], check=True)

# Build the critical-file baseline and the read-only pristine restore store.
critical = json.loads((SOURCE / 'critical-files.json').read_text())
if critical.get('schema') != 1 or not isinstance(critical.get('files'), list) or not critical['files']:
    fail('critical-files.json has an unsupported format')
pristine = SHARE / 'pristine'
if pristine.exists():
    shutil.rmtree(pristine)
pristine.mkdir(parents=True, mode=0o755)
entries = []
seen = set()
total_bytes = 0
for raw in critical['files']:
    identifier, path = raw.get('id'), raw.get('path')
    if not isinstance(identifier, str) or not ID.fullmatch(identifier) or identifier in seen:
        fail('invalid or duplicate critical file id')
    seen.add(identifier)
    if not isinstance(path, str) or not path.startswith(PREFIXES) or os.path.normpath(path) != path:
        fail('critical file path is outside protected locations: ' + str(path))
    source = ROOT / path.lstrip('/')
    if not os.path.lexists(source):
        fail('critical file is missing from the image: ' + path)
    link = None
    data_source = source
    stored_path = path
    if source.is_symlink():
        target = os.readlink(source)
        resolved = Path(os.path.realpath(source))
        if not resolved.is_relative_to(ROOT):
            fail('critical file symlink leaves the image: ' + path)
        link = {'path': path, 'target': target}
        stored_path = '/' + resolved.relative_to(ROOT).as_posix()
        data_source = resolved
    if not data_source.is_file():
        fail('critical file is not a regular file: ' + path)
    data = data_source.read_bytes()
    mode = stat.S_IMODE(data_source.stat().st_mode) & 0o777
    entry = {'id': identifier, 'path': stored_path, 'sha256': hashlib.sha256(data).hexdigest(),
             'size': len(data), 'mode': mode, 'restore': True}
    if link:
        entry['link'] = link
    entries.append(entry)
    (pristine / identifier).write_bytes(data)
    (pristine / identifier).chmod(0o644)
    os.chown(pristine / identifier, 0, 0)
    total_bytes += len(data)
(SHARE / 'baseline.json').write_text(json.dumps({'schema': 1, 'files': entries}, indent=2) + '\n')
(SHARE / 'baseline.json').chmod(0o644)
os.chown(SHARE / 'baseline.json', 0, 0)
own_tree(SHARE)

print('Aether Repair configured: %d critical files, %d bytes in the repair store, AI user aether-repair.' % (
    len(entries), total_bytes))
