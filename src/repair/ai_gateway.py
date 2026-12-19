#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Local-only AI planner gateway for Aether Repair.

Runs as the unprivileged aether-repair user. It starts the bundled llama.cpp
engine on a private Unix socket and accepts only root connections on its
systemd-activated socket. It forwards one bounded chat completion request per
connection and never accepts commands, tools or network addresses.
"""
import argparse
import http.client
import json
import os
import signal
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ENGINE_DIR = Path(os.environ.get('AETHER_REPAIR_ENGINE_DIR', '/opt/aether-repair/engine'))
MODEL = Path(os.environ.get('AETHER_REPAIR_MODEL', '/usr/share/aether-repair/models/model.gguf'))
ENGINE_SOCKET = ''
MAX_REQUEST = 60000
MAX_TOTAL_CHARS = 12000
MAX_SCHEMA_CHARS = 12000
MAX_TOKENS = 256
MAX_RESPONSE = 1024 * 1024
START_TIMEOUT = 300.0
ROLES = ('system', 'user', 'assistant')
MODEL_LABEL = 'Qwen2.5 0.5B Instruct (Q4_K_M)'


class UnixConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(ENGINE_SOCKET)


class UnixHandler(urllib.request.HTTPHandler):
    def http_open(self, request):
        return self.do_open(UnixConnection, request)


def opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), UnixHandler())


def start_engine(runtime):
    global ENGINE_SOCKET
    engine = ENGINE_DIR / 'llama-server'
    if not engine.is_file():
        raise RuntimeError('the local inference engine is not installed')
    if not MODEL.is_file() or MODEL.stat().st_size < 1024 * 1024:
        raise RuntimeError('the local repair model is not installed')
    ENGINE_SOCKET = str(Path(runtime) / 'engine.sock')
    if os.path.lexists(ENGINE_SOCKET):
        os.unlink(ENGINE_SOCKET)
    threads = str(os.cpu_count() or 1)
    env = {
        'PATH': '/usr/bin:/bin',
        'HOME': str(runtime),
        'TMPDIR': str(runtime),
        'LD_LIBRARY_PATH': str(ENGINE_DIR),
    }
    process = subprocess.Popen([
        str(engine), '--model', str(MODEL), '--alias', 'aether-repair',
        '--host', ENGINE_SOCKET, '--ctx-size', '4096', '--threads', threads,
        '--parallel', '1', '--n-gpu-layers', '0', '--log-disable',
    ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=env, close_fds=True)
    deadline = time.monotonic() + START_TIMEOUT
    client = opener()
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('the local inference engine exited during startup')
        try:
            with client.open('http://localhost/health', timeout=2) as response:
                if response.status == 200:
                    return process
        except (OSError, urllib.error.URLError, http.client.HTTPException):
            pass
        time.sleep(0.5)
    stop_engine(process)
    raise RuntimeError('the local inference engine did not become ready')


def stop_engine(process):
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    if ENGINE_SOCKET and os.path.lexists(ENGINE_SOCKET):
        try:
            os.unlink(ENGINE_SOCKET)
        except OSError:
            pass


def validate_response_format(value):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {'type', 'json_schema'} or value.get('type') != 'json_schema':
        raise ValueError('response_format has an unsupported format')
    wrapper = value.get('json_schema')
    if not isinstance(wrapper, dict) or set(wrapper) - {'name', 'strict', 'schema'}:
        raise ValueError('json_schema has an unsupported format')
    name = wrapper.get('name', 'plan')
    strict = wrapper.get('strict', True)
    schema = wrapper.get('schema')
    if not isinstance(name, str) or not 1 <= len(name) <= 64 or not isinstance(strict, bool):
        raise ValueError('json_schema name or strict flag is invalid')
    if not isinstance(schema, dict) or len(json.dumps(schema, separators=(',', ':'))) > MAX_SCHEMA_CHARS:
        raise ValueError('json_schema is missing or too large')
    return {'type': 'json_schema', 'json_schema': {'name': name, 'strict': strict, 'schema': schema}}


def validate_request(raw):
    try:
        value = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        raise ValueError('request is not valid JSON') from None
    if not isinstance(value, dict) or set(value) - {'messages', 'max_tokens', 'response_format'} \
            or 'messages' not in value:
        raise ValueError('request has an unsupported format')
    response_format = validate_response_format(value.get('response_format'))
    messages = value['messages']
    if not isinstance(messages, list) or not 1 <= len(messages) <= 4:
        raise ValueError('messages must be a short list')
    clean = []
    total = 0
    for item in messages:
        if not isinstance(item, dict) or set(item) != {'role', 'content'}:
            raise ValueError('each message needs only role and content')
        if item['role'] not in ROLES or not isinstance(item['content'], str):
            raise ValueError('message role or content is invalid')
        total += len(item['content'])
        clean.append({'role': item['role'], 'content': item['content']})
    if total > MAX_TOTAL_CHARS or not any(item['role'] == 'user' for item in clean):
        raise ValueError('message text is too large or has no user message')
    max_tokens = value.get('max_tokens', 200)
    if not isinstance(max_tokens, int) or not 1 <= max_tokens <= MAX_TOKENS:
        raise ValueError('max_tokens is invalid')
    return clean, max_tokens, response_format


def answer(raw):
    try:
        messages, max_tokens, response_format = validate_request(raw)
        request = {
            'model': 'aether-repair', 'messages': messages, 'max_tokens': max_tokens,
            'temperature': 0.0, 'stream': False,
        }
        if response_format is not None:
            request['response_format'] = response_format
        payload = json.dumps(request).encode('utf-8')
        request = urllib.request.Request('http://localhost/v1/chat/completions', data=payload,
                                         headers={'Content-Type': 'application/json'})
        with opener().open(request, timeout=360) as response:
            body = response.read(MAX_RESPONSE + 1)
        if len(body) > MAX_RESPONSE:
            raise RuntimeError('the model response is too large')
        text = json.loads(body)['choices'][0]['message']['content']
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError('the model returned an empty answer')
        return {'ok': True, 'answer': text, 'model': MODEL_LABEL}
    except ValueError as exc:
        return {'ok': False, 'error': str(exc)[:200]}
    except (OSError, urllib.error.URLError, http.client.HTTPException, RuntimeError, KeyError, TypeError):
        return {'ok': False, 'error': 'the local inference engine is unavailable or failed'}


def read_line(connection, limit):
    chunks = []
    total = 0
    while True:
        block = connection.recv(8192)
        if not block:
            break
        total += len(block)
        if total > limit:
            return None
        chunks.append(block)
        if b'\n' in block:
            break
    data = b''.join(chunks).split(b'\n', 1)[0]
    return data or None


def send_json(connection, value):
    connection.sendall((json.dumps(value, separators=(',', ':')) + '\n').encode('utf-8'))


def serve(server_socket, runtime, idle_seconds):
    process = None
    try:
        while True:
            server_socket.settimeout(idle_seconds)
            try:
                connection, _ = server_socket.accept()
            except socket.timeout:
                break
            connection.settimeout(10)
            try:
                credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
                _, uid, _ = struct.unpack('3i', credentials)
                if uid != 0:
                    send_json(connection, {'ok': False, 'error': 'root access is required'})
                    continue
                data = read_line(connection, MAX_REQUEST)
                if not data:
                    send_json(connection, {'ok': False, 'error': 'request is empty or too large'})
                    continue
                if process is None or process.poll() is not None:
                    if process is not None:
                        stop_engine(process)
                        process = None
                    process = start_engine(runtime)
                send_json(connection, answer(data))
            except Exception as exc:
                try:
                    send_json(connection, {'ok': False, 'error': 'local AI request failed: ' + type(exc).__name__})
                except OSError:
                    pass
            finally:
                connection.close()
    finally:
        stop_engine(process)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--activated', action='store_true', help='accept the systemd socket on fd 3')
    parser.add_argument('--listen', help='Unix socket path when not socket-activated')
    parser.add_argument('--runtime', help='private runtime directory for the engine socket')
    parser.add_argument('--idle', type=float, default=45.0, help='seconds to wait before exiting after a request')
    args = parser.parse_args(argv)
    runtime = Path(args.runtime or os.environ.get('RUNTIME_DIRECTORY') or '/run/aether-repair-ai')
    if runtime.is_symlink() or not runtime.is_dir():
        raise SystemExit('aether-repair-ai: runtime directory is unavailable')
    if runtime.stat().st_uid != os.geteuid() or runtime.stat().st_mode & 0o077:
        raise SystemExit('aether-repair-ai: runtime directory must be private and owned by this user')
    if args.activated:
        server = socket.socket(fileno=3)
        if server.family != socket.AF_UNIX or not server.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
            raise SystemExit('aether-repair-ai: invalid activation socket')
        listening = None
    else:
        if not args.listen:
            raise SystemExit('aether-repair-ai: --listen or --activated is required')
        listening = Path(args.listen)
        if os.path.lexists(listening):
            os.unlink(listening)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(listening))
        os.chmod(listening, 0o600)
        server.listen(8)
    def terminated(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, terminated)
    signal.signal(signal.SIGINT, terminated)
    try:
        serve(server, runtime, max(1.0, args.idle))
    finally:
        try:
            server.close()
        finally:
            if listening is not None and os.path.lexists(listening):
                try:
                    os.unlink(listening)
                except OSError:
                    pass
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as exc:
        print('aether-repair-ai: ' + str(exc), file=sys.stderr)
        sys.exit(1)
