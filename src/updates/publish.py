#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Publish verified Aether TUF releases to a Cloudflare R2 bucket prefix.

This tool is for the operator build host only. It reads R2 credentials from a
JSON file outside the repository and never writes them into metadata, target
artifacts, images or client configuration. It uses S3 Signature Version 4 with
the Python standard library.

Publish order is immutable targets first, then numbered root/targets/snapshot
metadata, then timestamp.json last. Existing objects are never deleted. A
versioned object may only be skipped when the remote bytes have the same length
and MD5 ETag; a conflicting object stops publication.

Examples (run on the Linux build host with the update dependencies installed):

    python3 publish.py publish --release-dir /staging/release-1 \
        --credentials /protected/r2-credentials.json

    python3 publish.py refresh-timestamp --release-dir /staging/release-1 \
        --root /protected/trusted-root.json \
        --signer-directory /protected/online-signers \
        --credentials /protected/r2-credentials.json \
        --output /staging/timestamp-2.json
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed
import hmac
import json
import os
import re
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives.serialization import load_pem_private_key
from securesystemslib.signer import CryptoSigner
from tuf.api.metadata import Metadata, MetaFile, Timestamp

from repository import LIFETIMES, sign_checked


class PublishError(RuntimeError):
    """A publication, credential or remote-state check failed."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_credentials(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise PublishError("R2 credential file must be a regular file")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PublishError("Could not read R2 credential file") from error
    required = ("endpoint", "bucket", "accessKeyId", "secretAccessKey")
    if not isinstance(data, dict) or any(not isinstance(data.get(k), str) or not data[k] for k in required):
        raise PublishError("R2 credential file is missing required fields")
    parsed = urllib.parse.urlsplit(data["endpoint"])
    if parsed.scheme != "https" or not parsed.hostname or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise PublishError("R2 endpoint must be an HTTPS origin without a path or query")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", data["bucket"]):
        raise PublishError("Invalid R2 bucket name")
    return {
        "endpoint": "https://" + parsed.netloc,
        "bucket": data["bucket"],
        "accessKeyId": data["accessKeyId"],
        "secretAccessKey": data["secretAccessKey"],
    }


def _quote(value: str) -> str:
    return urllib.parse.quote(value, safe="-_.~")


class R2Client:
    """Small S3-compatible client for one R2 bucket using SigV4."""

    def __init__(self, credentials: dict, *, timeout: float = 600.0):
        self.host = urllib.parse.urlsplit(credentials["endpoint"]).netloc
        self.endpoint = credentials["endpoint"]
        self.bucket = credentials["bucket"]
        self.access_key = credentials["accessKeyId"]
        self.secret_key = credentials["secretAccessKey"]
        self.timeout = timeout

    def _canonical_uri(self, key: str | None) -> str:
        path = "/" + self.bucket
        if key:
            if key.startswith("/") or ".." in key.split("/") or "\x00" in key or "\n" in key:
                raise PublishError("Unsafe object key")
            path += "/" + key
        return "/".join(_quote(segment) for segment in path.split("/"))

    @staticmethod
    def _canonical_query(query: dict[str, str] | None) -> str:
        if not query:
            return ""
        items = sorted((_quote(k), _quote(v)) for k, v in query.items())
        return "&".join(f"{k}={v}" for k, v in items)

    def _headers(self, method: str, key: str | None, query: dict[str, str] | None,
                 body: bytes, content_type: str | None,
                 cache_control: str | None) -> tuple[str, dict[str, str]]:
        now = _utc_now()
        date = now.strftime("%Y%m%d")
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        payload_hash = _sha256(body)
        canonical_uri = self._canonical_uri(key)
        canonical_query = self._canonical_query(query)
        signed = {
            "host": self.host,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        }
        if content_type:
            signed["content-type"] = content_type
        if cache_control:
            signed["cache-control"] = cache_control
        names = sorted(signed)
        canonical_headers = "".join(f"{name}:{signed[name].strip()}\n" for name in names)
        signed_headers = ";".join(names)
        canonical_request = "\n".join([
            method, canonical_uri, canonical_query, canonical_headers,
            signed_headers, payload_hash,
        ])
        scope = f"{date}/auto/s3/aws4_request"
        string_to_sign = "\n".join([
            "AWS4-HMAC-SHA256", amz_date, scope, _sha256(canonical_request.encode("utf-8")),
        ])

        def derive(secret: bytes, message: str) -> bytes:
            return hmac.new(secret, message.encode("utf-8"), hashlib.sha256).digest()

        key_date = derive(("AWS4" + self.secret_key).encode("utf-8"), date)
        key_region = derive(key_date, "auto")
        key_service = derive(key_region, "s3")
        signing_key = derive(key_service, "aws4_request")
        signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
        headers = {
            "Host": self.host,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
            "Authorization": (
                "AWS4-HMAC-SHA256 "
                f"Credential={self.access_key}/{scope}, "
                f"SignedHeaders={signed_headers}, Signature={signature}"
            ),
        }
        if content_type:
            headers["Content-Type"] = content_type
        if cache_control:
            headers["Cache-Control"] = cache_control
        return canonical_uri, headers

    def _request(self, method: str, key: str | None = None, *, query: dict[str, str] | None = None,
                 body: bytes = b"", content_type: str | None = None,
                 cache_control: str | None = None, allow_404: bool = False):
        if method in ("GET", "HEAD") and body:
            raise PublishError("GET and HEAD requests cannot have a body")
        canonical_uri, headers = self._headers(method, key, query, body, content_type, cache_control)
        url = self.endpoint + canonical_uri
        canonical_query = self._canonical_query(query)
        if canonical_query:
            url += "?" + canonical_query
        attempts = 3 if method in ("GET", "HEAD", "PUT") else 1
        for attempt in range(attempts):
            request = urllib.request.Request(url, data=body if method == "PUT" else None,
                                             headers=headers, method=method)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    data = b"" if method == "HEAD" else response.read()
                    return response.status, dict(response.headers.items()), data
            except urllib.error.HTTPError as error:
                status = error.code
                detail = b""
                try:
                    detail = error.read(4096)
                finally:
                    error.close()
                if status == 404 and allow_404:
                    return 404, {}, b""
                code = message = ""
                if detail:
                    try:
                        root = ET.fromstring(detail)
                        code = next((node.text or "" for node in root if node.tag.endswith("Code")), "")
                        message = next((node.text or "" for node in root if node.tag.endswith("Message")), "")
                    except ET.ParseError:
                        pass
                text = f"HTTP {status}" + (f" {code}: {message}" if code else "")
                if status >= 500 and attempt + 1 < attempts:
                    time.sleep(2 ** (attempt + 1))
                    continue
                raise PublishError(f"{method} {key or self.bucket} failed: {text[:500]}") from None
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                if attempt + 1 < attempts:
                    time.sleep(2 ** (attempt + 1))
                    continue
                raise PublishError(f"{method} {key or self.bucket} failed: network error") from error
        raise PublishError(f"{method} {key or self.bucket} failed")

    def head(self, key: str) -> dict | None:
        status, headers, _ = self._request("HEAD", key, allow_404=True)
        if status == 404:
            return None
        lowered = {k.lower(): v for k, v in headers.items()}
        return {
            "length": int(lowered.get("content-length", "0")),
            "etag": lowered.get("etag", "").strip('"').lower(),
            "content_type": lowered.get("content-type", ""),
        }

    def get(self, key: str) -> bytes | None:
        status, _, body = self._request("GET", key, allow_404=True)
        return None if status == 404 else body

    def list(self, prefix: str) -> list[str]:
        keys: list[str] = []
        token = None
        while True:
            query = {"list-type": "2", "prefix": prefix}
            if token:
                query["continuation-token"] = token
            status, _, body = self._request("GET", query=query)
            if status != 200:
                raise PublishError(f"ListObjectsV2 failed: HTTP {status}")
            root = ET.fromstring(body)
            namespace = root.tag[1:].split("}")[0] if root.tag.startswith("{") and "}" in root.tag else ""
            tag = (lambda name: f"{{{namespace}}}{name}") if namespace else (lambda name: name)
            for item in root.findall(tag("Contents")):
                key = item.findtext(tag("Key"))
                if key:
                    keys.append(key)
            truncated = (root.findtext(tag("IsTruncated")) or "").lower() == "true"
            if not truncated:
                return sorted(keys)
            token = root.findtext(tag("NextContinuationToken"))
            if not token:
                raise PublishError("Truncated list response has no continuation token")

    def put(self, key: str, data: bytes, content_type: str, cache_control: str) -> None:
        status, headers, _ = self._request("PUT", key, body=data,
                                           content_type=content_type, cache_control=cache_control)
        if status not in (200, 201, 204):
            raise PublishError(f"PUT {key} returned HTTP {status}")


def _prefix(value: str) -> str:
    prefix = value.strip("/")
    if not prefix or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", prefix) or any(
            part in ("", ".", "..") for part in prefix.split("/")):
        raise PublishError("Invalid repository prefix")
    if prefix == "development" or prefix.startswith("development/"):
        raise PublishError("Refusing to publish into the legacy development prefix")
    return prefix


def _metadata_files(release_dir: Path) -> tuple[list[Path], Path, bytes]:
    metadata = release_dir / "metadata"
    targets = release_dir / "targets"
    if release_dir.is_symlink() or not release_dir.is_dir() or metadata.is_symlink() or targets.is_symlink():
        raise PublishError("Release directory contains an unsafe path")
    if not metadata.is_dir() or not targets.is_dir():
        raise PublishError("Release directory must contain metadata/ and targets/")
    for folder in (metadata, targets):
        for entry in folder.rglob("*"):
            if entry.is_symlink():
                raise PublishError("Release directory must not contain symlinks")
    timestamp = metadata / "timestamp.json"
    if not timestamp.is_file():
        raise PublishError("Release metadata is missing timestamp.json")
    numbered = [p for p in metadata.iterdir()
                if p.is_file() and re.fullmatch(r"[0-9]+\.(root|targets|snapshot)\.json", p.name)]
    roles = {}
    for role in ("root", "targets", "snapshot"):
        matches = sorted((p for p in numbered if p.name.endswith(f".{role}.json")),
                         key=lambda p: int(p.name.split(".", 1)[0]))
        if not matches:
            raise PublishError(f"Release metadata is missing versioned {role} metadata")
        roles[role] = matches
    try:
        document = json.loads(timestamp.read_text(encoding="utf-8"))
        version = document["signed"]["version"]
    except (ValueError, KeyError, TypeError) as error:
        raise PublishError("timestamp.json is not valid TUF JSON") from error
    if not isinstance(version, int) or version < 1:
        raise PublishError("timestamp.json has an invalid version")
    snapshot = metadata / f"{version}.snapshot.json"
    target_metadata = metadata / f"{version}.targets.json"
    if not snapshot.is_file() or not target_metadata.is_file():
        raise PublishError("Release metadata versions are inconsistent with timestamp.json")
    targets_files = sorted(p for p in targets.rglob("*") if p.is_file())
    if not targets_files:
        raise PublishError("Release has no target artifacts")
    # Targets first; root before targets/snapshot metadata; timestamp stays last.
    files = [("target", p, targets_files) for p in targets_files]
    for role in ("root", "targets", "snapshot"):
        files.extend((role, p, None) for p in roles[role])
    return files, timestamp, timestamp.read_bytes()


def _upload_immutable(client: R2Client, key: str, data: bytes, content_type: str, cache_control: str) -> bool:
    existing = client.head(key)
    if existing is not None:
        if existing["length"] == len(data) and existing["etag"] == hashlib.md5(data).hexdigest():
            return False
        raise PublishError(f"Refusing to replace existing object {key}")
    client.put(key, data, content_type, cache_control)
    return True


def publish_release(release_dir: Path, credentials_path: Path, prefix: str, *, dry_run: bool = False) -> dict:
    prefix = _prefix(prefix)
    credentials = load_credentials(credentials_path)
    files, timestamp_path, timestamp_bytes = _metadata_files(release_dir)
    target_metadata = release_dir / "targets"
    metadata_dir = release_dir / "metadata"
    keyed: list[tuple[str, Path]] = []
    for kind, path, _ in files:
        if kind == "target":
            keyed.append((f"{prefix}/targets/{path.relative_to(target_metadata).as_posix()}", path))
        else:
            keyed.append((f"{prefix}/metadata/{path.name}", path))
    timestamp_key = f"{prefix}/metadata/timestamp.json"
    if dry_run:
        total = sum(p.stat().st_size for _, p in keyed) + len(timestamp_bytes)
        return {"dry_run": True, "objects": len(keyed) + 1, "bytes": total, "timestamp_key": timestamp_key}
    client = R2Client(credentials)
    timestamp_doc = json.loads(timestamp_bytes)
    version = timestamp_doc["signed"]["version"]
    remote_timestamp = client.get(timestamp_key)
    if remote_timestamp is not None:
        try:
            remote_version = json.loads(remote_timestamp)["signed"]["version"]
        except (ValueError, KeyError, TypeError) as error:
            raise PublishError("Remote timestamp.json is not valid TUF JSON") from error
        if version < remote_version:
            raise PublishError(f"Release version {version} is older than remote timestamp {remote_version}")
        if version == remote_version and remote_timestamp != timestamp_bytes:
            raise PublishError("Refusing to replace remote timestamp with different content at the same version")
    uploaded = skipped = 0
    uploaded_bytes = 0
    target_entries = [(kind, path) for kind, path, _ in files if kind == "target"]
    metadata_entries = [(kind, path) for kind, path, _ in files if kind != "target"]
    total_targets = len(target_entries)

    def upload_target(path: Path) -> tuple[str, int, bool]:
        key = f"{prefix}/targets/{path.relative_to(target_metadata).as_posix()}"
        data = path.read_bytes()
        content_type = "application/json" if path.suffix == ".json" else "application/octet-stream"
        new = _upload_immutable(client, key, data, content_type,
                                "public, max-age=31536000, immutable")
        return key, len(data), new

    seen_targets = 0
    workers = min(8, total_targets)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(upload_target, path) for _, path in target_entries]
        try:
            for future in as_completed(futures):
                _, size, new = future.result()
                if new:
                    uploaded += 1
                    uploaded_bytes += size
                else:
                    skipped += 1
                seen_targets += 1
                if seen_targets == 1 or seen_targets == total_targets or seen_targets % 25 == 0:
                    print(f"targets {seen_targets}/{total_targets} uploaded={uploaded} skipped={skipped}", flush=True)
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    for kind, path in metadata_entries:
        metadata_key = f"{prefix}/metadata/{path.name}"
        data = path.read_bytes()
        content_type = "application/json"
        new = _upload_immutable(client, metadata_key, data, content_type, "no-store")
        if new:
            uploaded += 1
            uploaded_bytes += len(data)
        else:
            skipped += 1
        print(f"{'uploaded' if new else 'already present'} {metadata_key}", flush=True)
    # timestamp.json is the publication commit point.
    remote_now = client.get(timestamp_key)
    if remote_now == timestamp_bytes:
        print(f"already present {timestamp_key}", flush=True)
        skipped += 1
    else:
        client.put(timestamp_key, timestamp_bytes, "application/json", "no-store")
        uploaded += 1
        uploaded_bytes += len(timestamp_bytes)
        print(f"uploaded {timestamp_key}", flush=True)
    readback = client.get(timestamp_key)
    if readback != timestamp_bytes:
        raise PublishError("Published timestamp.json readback differs from the signed local copy")
    return {"version": version, "uploaded": uploaded, "skipped": skipped,
            "uploaded_bytes": uploaded_bytes, "timestamp_key": timestamp_key}


def _load_signer(directory: Path, role: str, *, euid: int | None = None):
    if os.name != "posix":
        raise PublishError("Operational signing requires a Linux filesystem")
    euid = os.geteuid() if euid is None else euid
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != euid or info.st_mode & 0o077:
        raise PublishError("Signer directory must be owned by the invoker, mode 0700")
    keyfile = directory / f"{role}.pem"
    info = keyfile.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != euid or info.st_mode & 0o077:
        raise PublishError(f"Unsafe permissions for {role} signer")
    data = keyfile.read_bytes()
    password = None
    if b"ENCRYPTED PRIVATE KEY" in data:
        password = getpass.getpass(f"Unlock {role} signer locally: ").encode()
    return CryptoSigner(load_pem_private_key(data, password))


def refresh_timestamp(release_dir: Path, root_path: Path, signer_directory: Path,
                      credentials_path: Path, prefix: str, output: Path, *,
                      now: datetime | None = None) -> dict:
    prefix = _prefix(prefix)
    credentials = load_credentials(credentials_path)
    client = R2Client(credentials)
    timestamp_key = f"{prefix}/metadata/timestamp.json"
    remote_timestamp = client.get(timestamp_key)
    if remote_timestamp is None:
        raise PublishError("Remote timestamp.json does not exist; publish a release first")
    try:
        remote_doc = json.loads(remote_timestamp)
        remote_version = remote_doc["signed"]["version"]
        snapshot_meta = remote_doc["signed"]["meta"]["snapshot.json"]
        snapshot_version = snapshot_meta["version"]
        expected_hash = snapshot_meta["hashes"]["sha256"]
        expected_length = snapshot_meta["length"]
    except (ValueError, KeyError, TypeError) as error:
        raise PublishError("Remote timestamp.json has an unexpected format") from error
    snapshot_path = release_dir / "metadata" / f"{snapshot_version}.snapshot.json"
    if snapshot_path.is_symlink() or not snapshot_path.is_file():
        raise PublishError("Release directory has no local copy of the current snapshot")
    snapshot_bytes = snapshot_path.read_bytes()
    if len(snapshot_bytes) != expected_length or _sha256(snapshot_bytes) != expected_hash:
        raise PublishError("Local snapshot differs from the hash referenced by remote timestamp.json")
    root = Metadata.from_file(str(root_path))
    signer = _load_signer(signer_directory, "timestamp")
    moment = now or _utc_now()
    expires = moment + timedelta(days=LIFETIMES["timestamp"])
    timestamp = Metadata(Timestamp(version=remote_version + 1, expires=expires,
        snapshot_meta=MetaFile.from_data(snapshot_version, snapshot_bytes, ["sha256"])))
    signed_bytes = sign_checked(timestamp, "timestamp", {"timestamp": [signer]}, root)
    if output.exists() or output.is_symlink():
        raise PublishError("Refusing to overwrite the local timestamp output file")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as stream:
        stream.write(signed_bytes)
    os.chmod(output, 0o644)
    client.put(timestamp_key, signed_bytes, "application/json", "no-store")
    if client.get(timestamp_key) != signed_bytes:
        raise PublishError("Refreshed timestamp.json readback differs from the signed copy")
    print(f"refreshed {timestamp_key} to version {remote_version + 1}; expires {expires.isoformat()}", flush=True)
    return {"version": remote_version + 1, "expires": expires.isoformat(), "key": timestamp_key}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    publish = sub.add_parser("publish", help="publish an assembled release directory")
    publish.add_argument("--release-dir", required=True, type=Path)
    publish.add_argument("--credentials", required=True, type=Path)
    publish.add_argument("--prefix", default="aether")
    publish.add_argument("--dry-run", action="store_true")
    refresh = sub.add_parser("refresh-timestamp", help="sign and upload a fresh timestamp.json")
    refresh.add_argument("--release-dir", required=True, type=Path)
    refresh.add_argument("--root", required=True, type=Path)
    refresh.add_argument("--signer-directory", required=True, type=Path)
    refresh.add_argument("--credentials", required=True, type=Path)
    refresh.add_argument("--prefix", default="aether")
    refresh.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == "publish":
            receipt = publish_release(args.release_dir, args.credentials, args.prefix,
                                      dry_run=args.dry_run)
            if receipt.get("dry_run"):
                print(f"would publish {receipt['objects']} objects ({receipt['bytes']} bytes)")
            else:
                print(json.dumps({"version": receipt["version"], "uploaded": receipt["uploaded"],
                    "skipped": receipt["skipped"], "uploaded_bytes": receipt["uploaded_bytes"]}))
        else:
            receipt = refresh_timestamp(args.release_dir, args.root, args.signer_directory,
                                        args.credentials, args.prefix, args.output)
            print(json.dumps(receipt))
        return 0
    except PublishError as error:
        print(f"publish stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
