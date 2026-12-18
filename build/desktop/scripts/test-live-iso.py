#!/usr/bin/env python3
"""Verify the live ISO reaches the Aether desktop without any login.

Live media auto-logs in as the disposable `live` account (see
aether-live-autologin), so the installed-image harness, which expects a
greeter, does not apply. This waits for the initramfs handoff marker, polls the
framebuffer until the Plasma desktop renders, captures it as PNG, then requests
a clean shutdown from the live session and requires the live shutdown marker.
"""
from pathlib import Path
import json, shutil, socket, struct, subprocess, sys, time, zlib

mode = sys.argv[1] if len(sys.argv) > 1 else 'uefi'
if mode not in ('uefi', 'bios'):
    raise SystemExit('usage: test-live-iso.py uefi|bios')
iso = Path('/opt/aether/images/aether-0.3-x86_64-desktop.iso')
if not iso.is_file():
    raise SystemExit('ISO missing: ' + str(iso))
work = Path('/opt/aether/build') / ('live-test-' + mode + '-' + time.strftime('%Y%m%d-%H%M%S'))
work.mkdir(mode=0o700)
Path('/opt/aether/logs/desktop/current-test-live-' + mode).write_text(str(work) + '\n')
qmp = work / 'qmp.sock'
args = ['qemu-system-x86_64', '-machine', 'q35', '-accel', 'tcg,thread=multi', '-cpu', 'qemu64', '-smp', '6', '-m', '6144',
        '-display', 'none', '-vga', 'none', '-device', 'virtio-vga', '-monitor', 'none',
        '-serial', 'stdio', '-no-reboot', '-qmp', 'unix:' + str(qmp) + ',server=on,wait=off',
        '-drive', 'file=' + str(iso) + ',media=cdrom,readonly=on', '-boot', 'd']
if mode == 'uefi':
    shutil.copyfile('/usr/share/OVMF/OVMF_VARS_4M.fd', work / 'OVMF_VARS.fd')
    args += ['-drive', 'if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd',
             '-drive', 'if=pflash,format=raw,file=' + str(work / 'OVMF_VARS.fd')]

def phase(text):
    (work / 'status').write_text(text + '\n')
    print(text, flush=True)

class QMP:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(str(path))
        self.stream = self.sock.makefile('rwb', buffering=0)
        json.loads(self.stream.readline())
        self.call('qmp_capabilities')

    def call(self, name, arguments=None):
        self.stream.write((json.dumps({'execute': name, 'arguments': arguments or {}}) + '\n').encode())
        while True:
            result = json.loads(self.stream.readline())
            if 'error' in result:
                raise RuntimeError(result)
            if 'return' in result:
                return result['return']

def read_ppm(source):
    data = Path(source).read_bytes()
    if data[:2] != b'P6':
        raise RuntimeError('expected binary PPM from screendump')
    header = data.split(maxsplit=4)
    width, height, maxval = int(header[1]), int(header[2]), int(header[3])
    if maxval != 255:
        raise RuntimeError('unexpected maxval ' + str(maxval))
    return width, height, header[4]

def ppm_to_png(width, height, pixels, target):
    def chunk(tag, body):
        return struct.pack('>I', len(body)) + tag + body + struct.pack('>I', zlib.crc32(tag + body) & 0xffffffff)

    raw = b''.join(b'\x00' + pixels[y * width * 3:(y + 1) * width * 3] for y in range(height))
    out = b'\x89PNG\r\n\x1a\n'
    out += chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
    out += chunk(b'IDAT', zlib.compress(raw, 6))
    out += chunk(b'IEND', b'')
    Path(target).write_bytes(out)

def frame_stats(pixels):
    total = len(pixels) // 3
    lit = sum(1 for i in range(0, len(pixels), 3) if pixels[i] or pixels[i+1] or pixels[i+2])
    colors = {pixels[i:i+3] for i in range(0, len(pixels) - 2, 3 * 997)}
    return (lit / total if total else 0), len(colors)

def frame_diff(a, b):
    if len(a) != len(b):
        return 1.0
    step = 3 * 37
    indexes = range(0, len(a) - 2, step)
    changed = sum(1 for i in indexes if a[i:i+3] != b[i:i+3])
    return changed / max(1, len(indexes))

def screendump(q, name):
    ppm = work / (name + '.ppm')
    q.call('screendump', {'filename': str(ppm)})
    width, height, pixels = read_ppm(ppm)
    ppm_to_png(width, height, pixels, work / (name + '.png'))
    return pixels

def wait_for_change(q, baseline, threshold, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(2)
        pixels = screendump(q, 'poll')
        if frame_diff(baseline, pixels) > threshold:
            return pixels
    return None

def key_event(q, name, down):
    q.call('input-send-event', {'events': [{'type': 'key', 'data': {'down': down, 'key': {'type': 'qcode', 'data': name}}}]})
    time.sleep(0.05)

def send_keys(q, *names):
    for name in names:
        key_event(q, name, True)
    for name in reversed(names):
        key_event(q, name, False)
    time.sleep(0.15)

def type_text(q, text):
    for ch in text:
        if ch.islower() or ch.isdigit():
            send_keys(q, ch)
        elif ch == ' ':
            send_keys(q, 'spc')
        else:
            raise ValueError('unsupported character: ' + repr(ch))
        time.sleep(0.02)

log = (work / 'serial.log').open('w', buffering=1)
process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT)
try:
    deadline = time.time() + 480
    while time.time() < deadline:
        if b'AETHER_LIVE_SWITCH_ROOT' in (work / 'serial.log').read_bytes():
            break
        if process.poll() is not None:
            raise RuntimeError('QEMU exited during boot; inspect ' + str(work / 'serial.log'))
        time.sleep(2)
    else:
        raise RuntimeError('live initramfs never signalled the switch_root handoff')

    q = QMP(qmp)
    phase('SWITCH_ROOT_SEEN: waiting for Plasma desktop to render')
    ready = 0
    deadline = time.time() + 360
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError('QEMU exited before the desktop rendered; inspect ' + str(work / 'serial.log'))
        pixels = screendump(q, 'poll')
        lit, colors = frame_stats(pixels)
        if lit > 0.5 and colors > 64:
            ready += 1
            if ready >= 2:
                break
        else:
            ready = 0
        time.sleep(5)
    else:
        raise RuntimeError('live desktop did not render; inspect ' + str(work / 'serial.log'))

    desktop = screendump(q, 'desktop')
    phase('SCREENSHOT: ' + str(work / 'desktop.png'))
    time.sleep(5)

    # QMP system_powerdown sends an ACPI power-key event. In a Plasma session,
    # PowerDevil takes the logind handle-power-key inhibitor, so logind ignores
    # the event and the guest stays up. Open Konsole from KRunner and request
    # shutdown from the active live session instead.
    send_keys(q, 'meta_l', 'spc')
    if wait_for_change(q, desktop, 0.004, 45) is None:
        raise RuntimeError('KRunner did not open; inspect ' + str(work / 'poll.png'))
    time.sleep(2)
    type_text(q, 'konsole')
    if wait_for_change(q, desktop, 0.05, 45) is None:
        raise RuntimeError('KRunner did not show Konsole; inspect ' + str(work / 'poll.png'))
    time.sleep(1)
    send_keys(q, 'ret')
    if wait_for_change(q, desktop, 0.25, 100) is None:
        raise RuntimeError('Konsole did not open; inspect ' + str(work / 'poll.png'))
    time.sleep(8)
    type_text(q, 'systemctl poweroff')
    send_keys(q, 'ret')
    phase('POWEROFF_REQUESTED: waiting for clean shutdown marker')

    deadline = time.time() + 180
    while time.time() < deadline:
        if b'AETHER_LIVE_SHUTDOWN_CLEAN' in (work / 'serial.log').read_bytes():
            phase('PASS: live ISO booted to the desktop and powered off cleanly')
            break
        if process.poll() is not None:
            raise RuntimeError('QEMU exited before the clean shutdown marker')
        time.sleep(2)
    else:
        raise RuntimeError('live shutdown marker not observed; inspect ' + str(work / 'serial.log'))
finally:
    if process.poll() is None:
        process.terminate()
    log.close()
