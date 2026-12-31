#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build and apply an authoritative package ownership/dependency manifest.

The 0.3.x base image was produced by Linux From Scratch/BLFS, not by dpkg, and
its package database was synthesised from build logs. That database is useful
for querying the image, but it is not safe authority for an OS update: it has
no complete ownership guarantee and no dependency graph.

This module takes the next step without inventing ownership:

* ``inspect_deb`` reads one real .deb and records its control fields, payload,
  conffiles, maintainer scripts and file digests.
* ``build_manifest`` validates a complete package set and writes a canonical
  manifest. File collisions and unresolved dependencies fail the build.
* ``plan_migration`` audits an offline root against a manifest. It reports
  synthetic records, unowned critical files, files that would become unowned,
  hash mismatches and dependency errors. It never guesses an owner.
* ``apply_migration`` performs a backed-up, metadata-only migration after the
  plan is ready. It does not run maintainer scripts or install payloads; every
  payload file must already match the manifest. ``rollback_migration`` restores
  the previous database.

The manifest can be produced from the signed .deb packages of a new base image.
It is deliberately not a claim that the current 0.3.2 image has been migrated.
"""
from __future__ import annotations

import argparse
import base64
import fnmatch
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from inventory import audit, inside

SCHEMA = 1
KIND = "aether-package-manifest"
NATIVE_ARCHES = {
    "x86_64": "amd64", "aarch64": "arm64", "i686": "i386",
    "armv7l": "armhf", "armv7h": "armhf",
}
PACKAGE_NAME = re.compile(r"[a-z0-9][a-z0-9+.-]{0,127}\Z")
VERSION = re.compile(r"[A-Za-z0-9.+:~_-]{1,128}\Z")
RELATION = re.compile(
    r"(?P<name>[a-z0-9][a-z0-9+.-]{0,127})"
    r"(?::[a-z0-9-]+)?"
    r"(?:\s*\((?P<op><<|<=|>=|>>|=|<|>)\s*(?P<version>[^)]+)\))?\Z"
)
SCRIPT_NAMES = {
    "preinst", "postinst", "prerm", "postrm", "config", "triggers",
    "shlibs", "symbols", "templates",
}
CONTROL_ORDER = (
    "Package", "Source", "Version", "Architecture", "Maintainer",
    "Installed-Size", "Section", "Priority", "Essential", "Protected",
    "Multi-Arch", "Depends", "Pre-Depends", "Recommends", "Suggests",
    "Breaks", "Conflicts", "Replaces", "Provides", "Homepage",
)
EXCLUDED_OLD_PREFIXES = (
    "/var/lib/dpkg", "/var/lib/aether", "/var/log", "/var/cache",
    "/run", "/tmp", "/home", "/proc", "/sys", "/dev", "/media", "/mnt",
    "/lost+found",
)


class MigrationError(ValueError):
    """A manifest, audit or migration is unsafe or incomplete."""


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def manifest_digest(manifest: dict) -> str:
    body = {k: v for k, v in manifest.items() if k != "digest"}
    return hashlib.sha256(_canonical(body)).hexdigest()


def _ar_members(data: bytes):
    """Yield (name, payload) from a Unix ar archive without external tools."""
    if not data.startswith(b"!<arch>\n"):
        raise MigrationError("Package is not a Unix ar archive")
    offset = 8
    while offset < len(data):
        header = data[offset:offset + 60]
        if len(header) < 60:
            raise MigrationError("Truncated package archive header")
        name = header[0:16].decode("ascii", "replace").strip().rstrip("/")
        size_text = header[48:58].decode("ascii", "replace").strip()
        try:
            size = int(size_text)
        except ValueError:
            raise MigrationError("Invalid package archive member size") from None
        if size < 0 or offset + 60 + size > len(data):
            raise MigrationError("Truncated package archive member")
        start = offset + 60
        yield name, data[start:start + size]
        offset = start + size + (size % 2)


def parse_control(data: bytes) -> dict[str, str]:
    """Parse an RFC822-style Debian control file, including continuations."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise MigrationError("Package control is not UTF-8") from error
    if len(text) > 256 * 1024:
        raise MigrationError("Package control is too large")
    fields: dict[str, str] = {}
    current = None
    for line in text.splitlines():
        if line.startswith((" ", "\t")):
            if current is None:
                raise MigrationError("Control continuation without a field")
            fields[current] += "\n" + line[1:]
        elif not line:
            current = None
        elif ": " in line:
            key, value = line.split(": ", 1)
            if not key or key in fields:
                raise MigrationError("Invalid or duplicate control field")
            fields[key] = value
            current = key
        else:
            raise MigrationError("Invalid control line")
    return fields


def safe_payload_path(name: str) -> str | None:
    """Return an absolute payload path, or None for the archive root.

    Rejects traversal, absolute tar names and paths whose meaning could differ
    between tar and dpkg. Directories are represented exactly like files in the
    manifest and can be shared by packages.
    """
    if not isinstance(name, str):
        raise MigrationError("Payload path is not text")
    name = name.replace("\\", "/").rstrip("/")
    while name.startswith("./"):
        name = name[2:]
    if name in ("", "."):
        return None
    if name.startswith("/") or "\x00" in name or "\n" in name:
        raise MigrationError("Unsafe payload path")
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise MigrationError("Unsafe payload path")
    if len(name) > 4096:
        raise MigrationError("Payload path is too long")
    return "/" + name


@contextmanager
def _open_archive(data: bytes, deb_path: Path | None, *, control: bool):
    """Open a control/data tar, falling back to dpkg-deb for zstd archives.

    Python 3.13 and older do not ship a zstd tar reader, while modern
    `dpkg-deb --build` defaults to zstd. The installed dpkg-deb is the trusted
    parser in that case; it writes an uncompressed tar stream without executing
    package scripts. Windows tests use the in-memory gzip path and need no
    external tool.
    """
    archive = None
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
        # Force the compression/header read before handing the archive to the
        # caller. A deferred read error inside the caller's `with` block cannot
        # be retried with a second yield from a context manager.
        archive.getmembers()
    except (tarfile.TarError, NotImplementedError, OSError, EOFError) as primary:
        if archive is not None:
            archive.close()
        if deb_path is None:
            raise MigrationError("Invalid compressed package archive") from primary
    else:
        try:
            yield archive
        finally:
            archive.close()
        return
    # The fallback is intentionally a separate temp-file-backed stream so a
    # large data archive is not copied into memory merely to list its members.
    with tempfile.TemporaryFile() as raw:
        command = ["dpkg-deb", "--ctrl-tarfile" if control else "--fsys-tarfile", str(deb_path)]
        try:
            process = subprocess.run(command, stdout=raw, stderr=subprocess.PIPE, check=False)
        except OSError as error:
            raise MigrationError("dpkg-deb is required to read this compressed package") from error
        if process.returncode:
            detail = process.stderr.decode("utf-8", "replace").strip()
            raise MigrationError("dpkg-deb could not read package: " + (detail[:500] or "unknown error"))
        raw.seek(0)
        try:
            with tarfile.open(fileobj=raw, mode="r:") as archive:
                yield archive
        except tarfile.TarError as error:
            raise MigrationError("Invalid package archive from dpkg-deb") from error


def _read_control_member(data: bytes, name: str, deb_path: Path | None = None) -> bytes:
    try:
        with _open_archive(data, deb_path, control=True) as archive:
            member = archive.getmember("./" + name) if "./" + name in archive.getnames() else archive.getmember(name)
            if not member.isfile() or member.size > 1024 * 1024:
                raise MigrationError(f"Invalid control member {name}")
            stream = archive.extractfile(member)
            if stream is None:
                raise MigrationError(f"Unreadable control member {name}")
            return stream.read()
    except KeyError:
        raise MigrationError(f"Missing control member {name}") from None
    except tarfile.TarError as error:
        raise MigrationError("Invalid control archive") from error


def _payload_files(data: bytes, conffiles: set[str], deb_path: Path | None = None) -> list[dict]:
    result: list[dict] = []
    seen: set[str] = set()
    try:
        with _open_archive(data, deb_path, control=False) as archive:
            for member in archive:
                path = safe_payload_path(member.name)
                if path is None:
                    continue
                if path in seen:
                    raise MigrationError(f"Duplicate payload member: {path}")
                seen.add(path)
                entry = {"path": path, "mode": stat.S_IMODE(member.mode)}
                if member.isdir():
                    entry["kind"] = "directory"
                elif member.issym():
                    if not member.linkname or "\x00" in member.linkname or "\n" in member.linkname:
                        raise MigrationError(f"Invalid symlink target for {path}")
                    entry.update({"kind": "symlink", "target": member.linkname})
                elif member.islnk():
                    raise MigrationError(f"Hard-link payload members are not supported: {path}")
                elif member.isfile():
                    stream = archive.extractfile(member)
                    if stream is None:
                        raise MigrationError(f"Unreadable payload member: {path}")
                    sha = hashlib.sha256()
                    md5 = hashlib.md5()
                    total = 0
                    while True:
                        chunk = stream.read(1024 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > 512 * 1024 * 1024:
                            raise MigrationError(f"Payload member is too large: {path}")
                        sha.update(chunk)
                        md5.update(chunk)
                    entry.update({"kind": "file", "size": total, "sha256": sha.hexdigest()})
                    if path in conffiles:
                        entry["md5"] = md5.hexdigest()
                else:
                    raise MigrationError(f"Unsupported payload member: {path}")
                result.append(entry)
    except tarfile.TarError as error:
        raise MigrationError("Invalid package data archive") from error
    return sorted(result, key=lambda entry: entry["path"])


def inspect_deb(path: Path) -> dict:
    """Read one .deb into a package record suitable for a manifest."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise MigrationError(f"Package is not a regular file: {path}")
    data = path.read_bytes()
    if len(data) > 2 * 1024 * 1024 * 1024:
        raise MigrationError(f"Package is too large: {path}")
    members = list(_ar_members(data))
    names = [name for name, _ in members]
    if names.count("debian-binary") != 1:
        raise MigrationError("Package must contain exactly one debian-binary")
    binary = dict(members).get("debian-binary", b"")
    if not binary.startswith(b"2.0"):
        raise MigrationError("Unsupported dpkg package format")
    control_member = next((payload for name, payload in members if name.startswith("control.tar")), None)
    data_member = next((payload for name, payload in members if name.startswith("data.tar")), None)
    if control_member is None or data_member is None:
        raise MigrationError("Package lacks a control or data archive")
    fields = parse_control(_read_control_member(control_member, "control", path))
    name = fields.get("Package", "")
    version = fields.get("Version", "")
    architecture = fields.get("Architecture", "")
    if not PACKAGE_NAME.fullmatch(name):
        raise MigrationError(f"Invalid package name: {name!r}")
    if not VERSION.fullmatch(version):
        raise MigrationError(f"Invalid package version: {version!r}")
    if architecture not in ("all", "amd64", "arm64", "i386", "armhf"):
        raise MigrationError(f"Invalid package architecture: {architecture!r}")

    # The control archive may carry maintainer scripts and a conffiles list.
    scripts: dict[str, str] = {}
    conffiles: set[str] = set()
    try:
        with _open_archive(control_member, path, control=True) as archive:
            for member in archive:
                base = PurePosixPath(member.name).name
                if member.isdir():
                    continue
                if base == "conffiles":
                    raw = archive.extractfile(member)
                    if raw is None or member.size > 1024 * 1024:
                        raise MigrationError("Invalid conffiles member")
                    for line in raw.read().decode("utf-8").splitlines():
                        value = line.strip()
                        if value:
                            conffiles.add(safe_payload_path(value.lstrip("/")) or "")
                elif base in SCRIPT_NAMES:
                    raw = archive.extractfile(member)
                    if raw is None or member.size > 1024 * 1024:
                        raise MigrationError(f"Invalid script member: {base}")
                    scripts[base] = base64.b64encode(raw.read()).decode("ascii")
    except tarfile.TarError as error:
        raise MigrationError("Invalid package control archive") from error
    conffiles.discard("")

    files = _payload_files(data_member, conffiles, path)
    known = {entry["path"] for entry in files}
    if any(path not in known for path in conffiles):
        raise MigrationError("Conffile is not present in the package payload")
    file_md5 = hashlib.sha256(data).hexdigest()
    return {
        "name": name,
        "version": version,
        "architecture": architecture,
        "control": fields,
        "files": files,
        "conffiles": sorted(conffiles),
        "scripts": scripts,
        "source": {"filename": path.name, "sha256": file_md5},
    }


def _parse_relation(value: str) -> list[list[dict]]:
    result: list[list[dict]] = []
    if not value:
        return result
    for clause in value.split(","):
        clause = clause.strip()
        if not clause:
            continue
        alternatives = []
        for item in clause.split("|"):
            item = item.strip()
            match = RELATION.fullmatch(item)
            if not match:
                raise MigrationError(f"Invalid package relationship: {item!r}")
            alternatives.append({
                "name": match.group("name"),
                "operator": match.group("op"),
                "version": match.group("version"),
            })
        result.append(alternatives)
    return result


def _version_fragment(value: str, other: str) -> int:
    """Debian's version fragment ordering, including tilde and end-of-string."""
    i = j = 0
    while i < len(value) or j < len(other):
        while ((i < len(value) and not value[i].isdigit()) or
               (j < len(other) and not other[j].isdigit())):
            left = value[i] if i < len(value) and not value[i].isdigit() else ""
            right = other[j] if j < len(other) and not other[j].isdigit() else ""
            if left == right:
                if left:
                    i += 1
                    j += 1
                continue
            if left == "~":
                return -1
            if right == "~":
                return 1
            if not left:
                return -1
            if not right:
                return 1
            lo = ord(left) if left.isalpha() else ord(left) + 256
            ro = ord(right) if right.isalpha() else ord(right) + 256
            if lo != ro:
                return -1 if lo < ro else 1
            i += 1
            j += 1
        while i < len(value) and value[i] == "0":
            i += 1
        while j < len(other) and other[j] == "0":
            j += 1
        start_i, start_j = i, j
        while i < len(value) and value[i].isdigit():
            i += 1
        while j < len(other) and other[j].isdigit():
            j += 1
        left_digits = value[start_i:i]
        right_digits = other[start_j:j]
        if len(left_digits) != len(right_digits):
            return -1 if len(left_digits) < len(right_digits) else 1
        if left_digits != right_digits:
            return -1 if left_digits < right_digits else 1
    return 0


def compare_versions(left: str, right: str) -> int:
    """Compare two Debian package versions (-1, 0 or 1)."""
    def split(value):
        epoch = 0
        rest = value
        if ":" in rest:
            epoch_text, rest = rest.split(":", 1)
            if not epoch_text.isdigit():
                raise MigrationError(f"Invalid version epoch: {value!r}")
            epoch = int(epoch_text)
        if "-" in rest:
            upstream, revision = rest.rsplit("-", 1)
        else:
            upstream, revision = rest, ""
        return epoch, upstream, revision

    le, lu, lr = split(left)
    re_, ru, rr = split(right)
    if le != re_:
        return -1 if le < re_ else 1
    result = _version_fragment(lu, ru)
    if result:
        return result
    return _version_fragment(lr, rr)


def _versions_satisfy(version: str | None, operator: str | None, required: str | None) -> bool:
    if not operator:
        return True
    if version is None:
        return False
    comparison = compare_versions(version, required or "")
    return {
        "=": comparison == 0,
        "<<": comparison < 0, "<": comparison < 0,
        "<=": comparison <= 0,
        ">>": comparison > 0, ">": comparison > 0,
        ">=": comparison >= 0,
    }[operator]


def _providers(packages: dict) -> dict[str, list[tuple[str, str | None]]]:
    result: dict[str, list[tuple[str, str | None]]] = {}
    for package in packages.values():
        result.setdefault(package["name"], []).append((package["name"], package["version"]))
        for group in _parse_relation(package["control"].get("Provides", "")):
            for item in group:
                result.setdefault(item["name"], []).append((package["name"], item["version"]))
    return result


def _satisfied(alternative: dict, packages: dict, providers: dict, external: set[str]) -> bool:
    name = alternative["name"]
    if name in packages:
        return _versions_satisfy(packages[name]["version"], alternative["operator"], alternative["version"])
    if name in external:
        return True
    for _provider, version in providers.get(name, []):
        if _versions_satisfy(version, alternative["operator"], alternative["version"]):
            return True
    return False


def validate_manifest(manifest: dict, *, external_packages: set[str] | None = None) -> list[str]:
    """Return all structural, ownership and dependency problems in a manifest."""
    errors: list[str] = []
    if manifest.get("schema") != SCHEMA or manifest.get("kind") != KIND:
        return ["Manifest schema or kind is unsupported"]
    architecture = manifest.get("architecture")
    native = NATIVE_ARCHES.get(architecture)
    if native is None or manifest.get("native_architecture") != native:
        return ["Manifest architecture is invalid"]
    packages = manifest.get("packages")
    if not isinstance(packages, dict) or not packages:
        return ["Manifest contains no packages"]
    external = {name for name in (external_packages or set()) if isinstance(name, str)}
    owners: dict[str, list[str]] = {}
    for name, package in packages.items():
        if not isinstance(package, dict) or package.get("name") != name or not PACKAGE_NAME.fullmatch(name):
            errors.append(f"Invalid package record: {name!r}")
            continue
        if not VERSION.fullmatch(package.get("version", "")):
            errors.append(f"Invalid version for {name}")
        if package.get("architecture") not in ("all", native):
            errors.append(f"Wrong architecture for {name}")
        control = package.get("control")
        if not isinstance(control, dict):
            errors.append(f"Missing control fields for {name}")
            control = {}
        files = package.get("files")
        if not isinstance(files, list) or not files:
            errors.append(f"Package has no payload: {name}")
            files = []
        seen: set[str] = set()
        for entry in files:
            path = entry.get("path") if isinstance(entry, dict) else None
            if not isinstance(path, str) or not path.startswith("/") or path in seen:
                errors.append(f"Invalid or duplicate payload path in {name}")
                continue
            try:
                if safe_payload_path(path[1:]) != path:
                    errors.append(f"Unsafe payload path in {name}: {path}")
            except MigrationError:
                errors.append(f"Unsafe payload path in {name}: {path}")
            seen.add(path)
            kind = entry.get("kind")
            if kind not in ("file", "symlink", "directory"):
                errors.append(f"Invalid payload kind in {name}: {path}")
            if kind == "file" and not re.fullmatch(r"[a-f0-9]{64}", entry.get("sha256", "")):
                errors.append(f"Invalid file digest in {name}: {path}")
            if kind == "symlink" and not entry.get("target"):
                errors.append(f"Invalid symlink target in {name}: {path}")
            if kind != "directory":
                owners.setdefault(path, []).append(name)
        conffiles = package.get("conffiles")
        if not isinstance(conffiles, list) or any(path not in seen for path in conffiles):
            errors.append(f"Invalid conffile list in {name}")
    for path, names in owners.items():
        if len(names) > 1:
            errors.append(f"Payload ownership conflict: {path} ({', '.join(sorted(names))})")

    providers = _providers(packages)
    for name, package in packages.items():
        control = package.get("control") or {}
        for field in ("Depends", "Pre-Depends"):
            try:
                groups = _parse_relation(control.get(field, ""))
            except MigrationError as error:
                errors.append(f"{name}: {error}")
                continue
            for group in groups:
                if not any(_satisfied(item, packages, providers, external) for item in group):
                    alternatives = " | ".join(item["name"] for item in group)
                    errors.append(f"Unresolved {field} for {name}: {alternatives}")
                if all(item["name"] == name for item in group):
                    errors.append(f"Self-dependency for {name}")
        for field in ("Conflicts", "Breaks"):
            try:
                groups = _parse_relation(control.get(field, ""))
            except MigrationError as error:
                errors.append(f"{name}: {error}")
                continue
            for group in groups:
                for item in group:
                    if item["name"] != name and item["name"] in packages:
                        errors.append(f"{field} conflict for {name}: {item['name']}")
    return sorted(set(errors))


def build_manifest(package_paths, architecture: str, *, external_packages=None) -> dict:
    """Build and validate a manifest from real .deb files."""
    native = NATIVE_ARCHES.get(architecture)
    if native is None:
        raise MigrationError(f"Unsupported architecture: {architecture}")
    packages = {}
    sources = []
    for path in sorted((Path(value) for value in package_paths), key=lambda p: str(p)):
        package = inspect_deb(path)
        if package["name"] in packages:
            raise MigrationError(f"Duplicate package name: {package['name']}")
        packages[package["name"]] = package
        sources.append(package["source"])
    if not packages:
        raise MigrationError("No packages supplied")
    manifest = {
        "schema": SCHEMA,
        "kind": KIND,
        "architecture": architecture,
        "native_architecture": native,
        "packages": packages,
        "source_packages": sources,
    }
    errors = validate_manifest(manifest, external_packages=set(external_packages or ()))
    if errors:
        raise MigrationError("Manifest validation failed:\n" + "\n".join(errors))
    manifest["digest"] = manifest_digest(manifest)
    return manifest


def load_manifest(path: Path) -> dict:
    try:
        manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise MigrationError(f"Cannot read manifest: {error}") from error
    if not isinstance(manifest, dict):
        raise MigrationError("Manifest is not an object")
    errors = validate_manifest(manifest)
    if errors:
        raise MigrationError("Manifest validation failed:\n" + "\n".join(errors))
    if manifest.get("digest") != manifest_digest(manifest):
        raise MigrationError("Manifest digest does not match its contents")
    return manifest


def write_manifest(manifest: dict, path: Path) -> None:
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite manifest: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(path, 0o644)


def _matches_generated(path: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def load_generated(path: Path | None) -> tuple[str, ...]:
    """Read reviewed generated-file patterns from a JSON list or rules object."""
    if path is None:
        return ()
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as error:
        raise MigrationError(f"Cannot read generated-file list: {error}") from error
    except json.JSONDecodeError as error:
        raise MigrationError(f"Generated-file list is not valid JSON: {error}") from error
    values = data.get("generated", []) if isinstance(data, dict) else data
    if not isinstance(values, list) or any(
            not isinstance(item, str) or not item.startswith("/") for item in values):
        raise MigrationError("Generated-file patterns must be absolute paths")
    return tuple(values)


def _status_packages(root: Path) -> dict[str, dict]:
    path = root / "var/lib/dpkg/status"
    if path.is_symlink() or not path.is_file():
        raise MigrationError("Installed dpkg status is missing or unsafe")
    result = {}
    for stanza in path.read_text(encoding="utf-8").split("\n\n"):
        fields = {}
        current = None
        for line in stanza.splitlines():
            if line.startswith((" ", "\t")):
                if current:
                    fields[current] += "\n" + line[1:]
            elif ": " in line:
                key, value = line.split(": ", 1)
                fields[key] = value
                current = key
        name = fields.get("Package")
        if not name:
            continue
        result[name] = {
            "name": name,
            "version": fields.get("Version", ""),
            "section": fields.get("Section", ""),
            "maintainer": fields.get("Maintainer", ""),
            "synthetic": fields.get("Section") == "aether-synthetic" or "synthetic" in fields.get("Maintainer", "").lower(),
        }
    return result


def _old_owned(root: Path) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    info = root / "var/lib/dpkg/info"
    if info.is_symlink() or not info.is_dir():
        raise MigrationError("Installed dpkg info directory is missing or unsafe")
    for manifest in sorted(info.glob("*.list")):
        if manifest.is_symlink() or not manifest.is_file():
            raise MigrationError("Installed dpkg list is missing or unsafe")
        owner = manifest.name[:-5].split(":", 1)[0]
        for logical in manifest.read_text(encoding="utf-8", errors="replace").splitlines():
            if not logical.startswith("/") or ".." in PurePosixPath(logical).parts:
                continue
            result.setdefault(logical, set()).add(owner)
    return result


def _resolved_key(root: Path, logical: str) -> str | None:
    try:
        return str(inside(root, logical).relative_to(root))
    except (OSError, ValueError):
        return None


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def plan_migration(root: Path, manifest: dict, *, name_map=None, allow_external=False,
                   generated=()) -> dict:
    """Audit an offline root and produce a fail-closed migration plan."""
    root = Path(root).resolve(strict=True)
    if not manifest.get("digest") or manifest.get("digest") != manifest_digest(manifest):
        raise MigrationError("Manifest digest is missing or invalid")
    external = set(_status_packages(root)) if allow_external else set()
    errors = validate_manifest(manifest, external_packages=external)
    if errors:
        raise MigrationError("Manifest validation failed:\n" + "\n".join(errors))
    inventory = audit(root)
    old = _status_packages(root)
    owned = _old_owned(root)
    mapping = dict(name_map or {})
    packages = manifest["packages"]
    for old_name, new_name in mapping.items():
        if old_name not in old:
            raise MigrationError(f"Mapping references an uninstalled package: {old_name}")
        if new_name not in packages:
            raise MigrationError(f"Mapping target is not in the manifest: {new_name}")
    replacements = {}
    missing_replacements = []
    for old_name in sorted(old):
        target = mapping.get(old_name, old_name)
        if target in packages:
            replacements[old_name] = target
        else:
            missing_replacements.append(old_name)
    manifest_paths = {entry["path"] for package in packages.values() for entry in package["files"]}
    manifest_resolved = {}
    for path in manifest_paths:
        key = _resolved_key(root, path)
        if key:
            manifest_resolved[key] = path
    missing_files = []
    file_mismatches = []
    modified_conffiles = []
    for package in packages.values():
        conffiles = set(package.get("conffiles", []))
        for entry in package["files"]:
            path = entry["path"]
            raw = root / path.lstrip("/")
            try:
                info = raw.lstat()
            except OSError:
                missing_files.append(path)
                continue
            kind = entry["kind"]
            if kind == "directory":
                if not raw.is_dir() or raw.is_symlink():
                    file_mismatches.append({"path": path, "reason": "expected directory"})
                continue
            if kind == "symlink":
                if not raw.is_symlink():
                    file_mismatches.append({"path": path, "reason": "expected symlink"})
                elif os.readlink(raw) != entry["target"]:
                    file_mismatches.append({"path": path, "reason": "symlink target differs"})
                continue
            if raw.is_symlink() or not raw.is_file():
                file_mismatches.append({"path": path, "reason": "expected regular file"})
                continue
            with raw.open("rb") as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual != entry["sha256"]:
                if path in conffiles:
                    modified_conffiles.append(path)
                else:
                    file_mismatches.append({"path": path, "reason": "file digest differs"})
    patterns = tuple(generated)
    unowned = []
    generated_critical = []
    critical = set(inventory.get("files", {}))
    for path in sorted(critical):
        if path in manifest_paths or path.lstrip("/") in manifest_resolved:
            continue
        if _matches_generated(path, patterns):
            generated_critical.append(path)
            continue
        unowned.append(path)
    unmigrated = []
    for path in sorted(owned):
        if path in manifest_paths:
            continue
        key = _resolved_key(root, path)
        if key in manifest_resolved:
            continue
        if any(path.startswith(prefix + "/") or path == prefix for prefix in EXCLUDED_OLD_PREFIXES):
            continue
        raw = root / path.lstrip("/")
        try:
            info = raw.lstat()
        except OSError:
            continue
        if stat.S_ISDIR(info.st_mode) and not raw.is_symlink():
            continue
        unmigrated.append(path)
    blockers = []
    for label, values in (
        ("missing files", missing_files),
        ("file mismatches", [item["path"] + ": " + item["reason"] for item in file_mismatches]),
        ("unowned critical files", unowned),
        ("files that would become unowned", unmigrated),
        ("packages without a replacement", missing_replacements),
    ):
        if values:
            blockers.append(f"{label}: " + ", ".join(values[:20]) + (" ..." if len(values) > 20 else ""))
    if errors:
        blockers.extend(errors)
    return {
        "schema": SCHEMA,
        "manifest_digest": manifest["digest"],
        "root": str(root),
        "ready": not blockers,
        "blockers": blockers,
        "synthetic_packages": sorted(name for name, value in old.items() if value["synthetic"]),
        "old_packages": sorted(old),
        "replacements": replacements,
        "missing_replacements": missing_replacements,
        "removed_packages": sorted(set(old) - set(replacements)),
        "new_packages": sorted(packages),
        "critical_files": len(critical),
        "unowned_critical": unowned,
        "generated_critical": generated_critical,
        "unmigrated_files": unmigrated,
        "missing_files": missing_files,
        "file_mismatches": file_mismatches,
        "modified_conffiles": modified_conffiles,
        "old_ownership_conflicts": inventory.get("ownership_conflicts", []),
        "dependency_errors": errors,
    }


def _status_text(manifest: dict, package: dict, conffile_md5: dict[str, str]) -> str:
    control = package["control"]
    fields = {}
    fields["Package"] = package["name"]
    fields["Status"] = "install ok installed"
    for key in CONTROL_ORDER:
        if key in control:
            fields[key] = control[key]
    fields.setdefault("Architecture", package["architecture"])
    fields.setdefault("Maintainer", "Aether Linux developers")
    fields.setdefault("Section", "aether")
    fields.setdefault("Priority", "optional")
    fields.setdefault("Description", "Aether source-built package")
    size = sum(entry.get("size", 0) for entry in package["files"] if entry["kind"] == "file")
    fields.setdefault("Installed-Size", str(max(1, size // 1024)))
    if conffile_md5:
        lines = "\n".join(f" {digest} {path}" for path, digest in sorted(conffile_md5.items()))
        fields["Conffiles"] = "\n" + lines
    ordered = {}
    for key in ("Package", "Status", "Priority", "Section", "Installed-Size", "Maintainer",
                "Architecture", "Version", "Source", "Essential", "Protected", "Multi-Arch",
                "Depends", "Pre-Depends", "Recommends", "Suggests", "Conflicts", "Breaks",
                "Replaces", "Provides", "Homepage", "Description", "Conffiles"):
        if key in fields:
            ordered[key] = fields[key]
    def render(value: str) -> str:
        return value.replace("\n", "\n ")
    return "\n".join(f"{key}: {render(value)}" for key, value in ordered.items()) + "\n"


def _write_info(root: Path, destination: Path, package: dict) -> dict[str, str]:
    destination.mkdir(parents=True, mode=0o700, exist_ok=True)
    lists = "\n".join(entry["path"] for entry in package["files"]) + "\n"
    (destination / (package["name"] + ".list")).write_text(lists, encoding="utf-8")
    md5_lines = []
    conffile_md5 = {}
    for entry in package["files"]:
        if entry["kind"] != "file":
            continue
        raw = inside(root, entry["path"])
        digest = _md5(raw)
        md5_lines.append(f"{digest}  {entry['path'].lstrip('/')}")
        if entry["path"] in package.get("conffiles", []):
            conffile_md5[entry["path"]] = entry.get("md5", digest)
    (destination / (package["name"] + ".md5sums")).write_text("\n".join(md5_lines) + "\n", encoding="utf-8")
    for name, encoded in package.get("scripts", {}).items():
        data = base64.b64decode(encoded, validate=True)
        path = destination / f"{package['name']}.{name}"
        path.write_bytes(data)
        os.chmod(path, 0o755)
    if package.get("conffiles"):
        (destination / (package["name"] + ".conffiles")).write_text(
            "\n".join(package["conffiles"]) + "\n", encoding="utf-8")
    # Return the distributed conffile hashes so status carries the original
    # hashes, allowing dpkg to detect local changes after migration.
    return conffile_md5


def apply_migration(root: Path, manifest: dict, *, name_map=None, allow_external=False,
                    generated=()) -> dict:
    """Apply a validated metadata migration to an offline root.

    Every payload file must already match the manifest. The old status and
    info directory are copied to a private backup before any live rename.
    Maintainer scripts are written but never executed.
    """
    root = Path(root).resolve(strict=True)
    if root == Path("/"):
        raise MigrationError("Refusing to migrate the running system; mount an offline root")
    plan = plan_migration(root, manifest, name_map=name_map, allow_external=allow_external,
                          generated=generated)
    if not plan["ready"]:
        raise MigrationError("Migration is not ready:\n" + "\n".join(plan["blockers"]))
    packages = manifest["packages"]
    dpkg = root / "var/lib/dpkg"
    status = dpkg / "status"
    info = dpkg / "info"
    if status.is_symlink() or info.is_symlink() or not info.is_dir():
        raise MigrationError("Installed dpkg database contains unsafe links")
    base = root / "var/lib/aether/ownership-migrations"
    if base.is_symlink():
        raise MigrationError("Migration backup directory is a symlink")
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup = base / (time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:8])
    backup.mkdir(mode=0o700)
    shutil.copy2(status, backup / "status")
    shutil.copytree(info, backup / "info")
    (backup / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (backup / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    os.chmod(backup / "manifest.json", 0o600)
    os.chmod(backup / "plan.json", 0o600)

    new_info = dpkg / (".aether-info-" + backup.name)
    stanzas = []
    for name in sorted(packages):
        package = packages[name]
        conffile_md5 = _write_info(root, new_info, package)
        stanzas.append(_status_text(manifest, package, conffile_md5))
    new_status = dpkg / (".aether-status-" + backup.name)
    new_status.write_text("\n".join(stanzas), encoding="utf-8")
    os.chmod(new_status, 0o644)
    old_status = backup / "status.live"
    old_info = backup / "info.live"
    moved_status = moved_info = False
    try:
        os.replace(status, old_status)
        moved_status = True
        os.replace(info, old_info)
        moved_info = True
        os.replace(new_status, status)
        os.replace(new_info, info)
    except Exception:
        # Restore both halves even if the failure happened after the new
        # status had already been installed but before the info directory moved.
        if moved_status and old_status.exists():
            if status.exists():
                os.replace(status, backup / "status.failed")
            os.replace(old_status, status)
        if moved_info and old_info.exists():
            if info.exists():
                os.replace(info, backup / "info.failed")
            os.replace(old_info, info)
        shutil.rmtree(new_info, ignore_errors=True)
        new_status.unlink(missing_ok=True)
        raise
    receipt = {
        "schema": SCHEMA,
        "manifest_digest": manifest["digest"],
        "backup": str(backup),
        "packages": sorted(packages),
        "modified_conffiles": plan["modified_conffiles"],
        "applied_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "scripts_executed": False,
    }
    (backup / "migration.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    os.chmod(backup / "migration.json", 0o600)
    return receipt


def rollback_migration(root: Path, backup: Path) -> dict:
    """Restore the status/info database saved by apply_migration."""
    root = Path(root).resolve(strict=True)
    if root == Path("/"):
        raise MigrationError("Refusing to roll back the running system; mount an offline root")
    backup = Path(backup).resolve(strict=True)
    status = backup / "status"
    info = backup / "info"
    if status.is_symlink() or not status.is_file() or info.is_symlink() or not info.is_dir():
        raise MigrationError("Backup does not contain a complete dpkg database")
    dpkg = root / "var/lib/dpkg"
    live_status = dpkg / "status"
    live_info = dpkg / "info"
    if live_status.is_symlink() or live_info.is_symlink():
        raise MigrationError("Live dpkg database contains unsafe links")
    aside = backup / "rolled-forward"
    aside_status = aside / "status"
    aside_info = aside / "info"
    aside.mkdir(exist_ok=True, mode=0o700)
    moved_status = moved_info = False
    try:
        if live_status.exists():
            os.replace(live_status, aside_status)
            moved_status = True
        if live_info.exists():
            os.replace(live_info, aside_info)
            moved_info = True
        os.replace(status, live_status)
        os.replace(info, live_info)
    except Exception:
        # A rollback is itself atomic in the normal case. If the second rename
        # fails, put the previous live halves back rather than leaving a mixed
        # old/new dpkg database.
        if moved_status and aside_status.exists():
            if live_status.exists():
                os.replace(live_status, backup / "rollback-status.failed")
            os.replace(aside_status, live_status)
        if moved_info and aside_info.exists():
            if live_info.exists():
                os.replace(live_info, backup / "rollback-info.failed")
            os.replace(aside_info, live_info)
        raise
    receipt = {
        "schema": SCHEMA,
        "backup": str(backup),
        "restored_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "scripts_executed": False,
    }
    (backup / "rollback.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def check_root(root: Path, manifest: dict | None = None, *, generated=()) -> dict:
    """Fail closed unless an offline root is safe to use with OS updates.

    Without a manifest this verifies that the dpkg database no longer carries
    synthetic records and that critical runtime files have one owner. With a
    manifest it additionally requires a ready migration plan, so an image build
    can use the same authority that an offline migration will apply.
    """
    root = Path(root).resolve(strict=True)
    old = _status_packages(root)
    inventory = audit(root)
    blockers = []
    patterns = tuple(generated)
    generated_critical = [path for path in inventory["unowned"] if _matches_generated(path, patterns)]
    generated_set = set(generated_critical)
    unowned = [path for path in inventory["unowned"] if path not in generated_set]
    synthetic = sorted(name for name, value in old.items() if value["synthetic"])
    if not old:
        blockers.append("dpkg contains no installed package records")
    if synthetic:
        blockers.append("synthetic package records: " + ", ".join(synthetic[:20]))
    if unowned:
        blockers.append("unowned critical files: " + ", ".join(unowned[:20]))
    if inventory["ownership_conflicts"]:
        blockers.append("ownership conflicts: " + ", ".join(
            item["path"] for item in inventory["ownership_conflicts"][:20]))
    if inventory["metadata_errors"]:
        blockers.append("invalid package metadata: " + ", ".join(
            item["manifest"] + ": " + item["reason"] for item in inventory["metadata_errors"][:20]))
    plan = None
    if manifest is not None:
        plan = plan_migration(root, manifest, generated=generated)
        if not plan["ready"]:
            blockers.extend(plan["blockers"])
    return {
        "schema": SCHEMA,
        "root": str(root),
        "ready": not blockers,
        "blockers": blockers,
        "synthetic_packages": synthetic,
        "unowned_critical": unowned,
        "generated_critical": generated_critical,
        "ownership_conflicts": inventory["ownership_conflicts"],
        "metadata_errors": inventory["metadata_errors"],
        "manifest_digest": manifest.get("digest") if manifest else None,
        "plan_ready": plan["ready"] if plan else None,
    }


def _package_paths(values: list[Path]) -> list[Path]:
    result = []
    for value in values:
        if value.is_symlink():
            raise MigrationError(f"Package path must not be a symlink: {value}")
        if value.is_dir():
            result.extend(path for path in value.rglob("*.deb") if path.is_file() and not path.is_symlink())
        elif value.is_file():
            result.append(value)
        else:
            raise MigrationError(f"Package path is not a regular file or directory: {value}")
    return sorted(set(result), key=lambda path: str(path))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="build a manifest from signed .deb files")
    build.add_argument("--packages", nargs="+", type=Path, required=True)
    build.add_argument("--architecture", required=True, choices=sorted(NATIVE_ARCHES))
    build.add_argument("--output", type=Path, required=True)
    inspect = sub.add_parser("inspect", help="audit an offline root without changing it")
    inspect.add_argument("--root", type=Path, required=True)
    inspect.add_argument("--manifest", type=Path, required=True)
    inspect.add_argument("--output", type=Path)
    inspect.add_argument("--generated", type=Path,
                         help="reviewed generated-file patterns (JSON list or rules object)")
    inspect.add_argument("--require-ready", action="store_true")
    check = sub.add_parser("check", help="fail closed if an image root is not update-safe")
    check.add_argument("--root", type=Path, required=True)
    check.add_argument("--manifest", type=Path)
    check.add_argument("--output", type=Path)
    check.add_argument("--generated", type=Path,
                       help="reviewed generated-file patterns (JSON list or rules object)")
    apply = sub.add_parser("apply", help="apply a ready migration to an offline root")
    apply.add_argument("--root", type=Path, required=True)
    apply.add_argument("--manifest", type=Path, required=True)
    apply.add_argument("--map", action="append", default=[], metavar="OLD=NEW")
    apply.add_argument("--generated", type=Path,
                       help="reviewed generated-file patterns (JSON list or rules object)")
    apply.add_argument("--confirm", required=True)
    rollback = sub.add_parser("rollback", help="restore a saved migration backup")
    rollback.add_argument("--root", type=Path, required=True)
    rollback.add_argument("--backup", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "build":
            manifest = build_manifest(_package_paths(args.packages), args.architecture)
            write_manifest(manifest, args.output)
            print(f"Wrote manifest with {len(manifest['packages'])} packages: {args.output}")
            return 0
        if args.command == "inspect":
            manifest = load_manifest(args.manifest)
            plan = plan_migration(args.root, manifest, generated=load_generated(args.generated))
            if args.output:
                args.output.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({key: plan[key] for key in ("ready", "synthetic_packages", "unowned_critical",
                "generated_critical", "unmigrated_files", "dependency_errors")}, indent=2))
            return 0 if plan["ready"] or not args.require_ready else 1
        if args.command == "check":
            manifest = load_manifest(args.manifest) if args.manifest else None
            result = check_root(args.root, manifest, generated=load_generated(args.generated))
            if args.output:
                args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(result, indent=2))
            return 0 if result["ready"] else 1
        if args.command == "apply":
            if args.confirm != "MIGRATE":
                parser.error("--confirm MIGRATE is required")
            name_map = {}
            for item in args.map:
                if item.count("=") != 1:
                    parser.error("--map must be OLD=NEW")
                old, new = item.split("=", 1)
                name_map[old] = new
            manifest = load_manifest(args.manifest)
            receipt = apply_migration(args.root, manifest, name_map=name_map,
                                      generated=load_generated(args.generated))
            print(json.dumps(receipt, indent=2))
            return 0
        if args.command == "rollback":
            print(json.dumps(rollback_migration(args.root, args.backup), indent=2))
            return 0
    except (MigrationError, OSError, ValueError) as error:
        print(f"package migration: {error}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
