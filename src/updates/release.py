#!/usr/bin/env python3
"""Assemble already-signed Aether packages into a TUF publication directory.

Usage: python release.py --plan release-plan.json --root trusted-root.json
         --signer-directory /protected/online-signers --output /staging/release-1

Only targets/snapshot/timestamp keys are needed. Root keys stay offline.
This tool neither uploads artifacts nor installs software.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.serialization import load_pem_private_key
from securesystemslib.signer import CryptoSigner
from tuf.api.metadata import Metadata

from package_migration import MigrationError, build_manifest, inspect_deb
from package_signing import verify_package
from repository import build_repository


def load_signers(directory: Path) -> dict:
    if os.name != "posix":
        raise RuntimeError("Operational signer loading requires a Linux filesystem; Windows tests use disposable keys")
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise PermissionError("Signer directory must be owned by the caller, mode 0700")
    signers = {}
    for role in ("targets", "snapshot", "timestamp"):
        keyfile = directory / f"{role}.pem"
        info = keyfile.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise PermissionError(f"Unsafe permissions for {role} signer")
        data = keyfile.read_bytes()
        password = None
        if b"ENCRYPTED PRIVATE KEY" in data:
            password = getpass.getpass(f"Unlock {role} signer locally: ").encode()
        signers[role] = [CryptoSigner(load_pem_private_key(data, password))]
    return signers


def ar_members(data: bytes):
    """Yield (name, payload) for each member of a Unix `ar` archive.

    A .deb is an ar archive of debian-binary, control.tar.* and data.tar.*.
    """
    if not data.startswith(b"!<arch>\n"):
        raise ValueError("Package is not a dpkg archive")
    offset = 8
    while offset < len(data):
        header = data[offset:offset + 60]
        if len(header) < 60:
            raise ValueError("Truncated dpkg archive header")
        name = header[0:16].decode("ascii", "replace").strip().rstrip("/")
        try:
            size = int(header[48:58].decode("ascii").strip())
        except ValueError:
            raise ValueError("Invalid dpkg archive member header") from None
        start = offset + 60
        payload = data[start:start + size]
        if len(payload) != size:
            raise ValueError("Truncated dpkg archive member")
        yield name, payload
        offset = start + size + (size % 2)


def inspect_package(path: Path) -> dict:
    """Read a package identity using the same parser as the migration tool.

    The shared parser handles modern zstd-compressed control and data archives;
    a control-only reader would reject packages produced by `dpkg-deb --build`
    on current Debian/Ubuntu hosts.
    """
    package = inspect_deb(Path(path))
    control = package["control"]
    return {key: control[key] for key in ("Package", "Version", "Architecture") if key in control}


def prepare_files(plan: dict, temporary: Path, *, gpgv="gpgv") -> dict:
    if plan["channel"] not in ("development", "testing", "stable"):
        raise ValueError("Unknown release channel")
    if plan["architecture"] not in ("i686", "x86_64", "aarch64", "armv7h"):
        raise ValueError("Unknown architecture; x64 is an alias of x86_64")
    files, packages, names = {}, [], set()
    for entry in plan["packages"]:
        archive = Path(entry["archive"])
        if archive.is_symlink() or not archive.is_file():
            raise ValueError("Package must be a regular file")
        archive = archive.resolve()
        if archive.name in names or not re.fullmatch(r"[A-Za-z0-9_.+:%~-]+\.deb", archive.name):
            raise ValueError("Duplicate or invalid package filename")
        names.add(archive.name)
        if archive.is_symlink() or not archive.is_file():
            raise ValueError("Package must be a regular file")
        data = archive.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError("Package differs from the reviewed release plan")
        verify_package(archive, Path(plan["public_keyring"]), plan["signer_fingerprint"], gpgv=gpgv)
        identity = inspect_package(archive)
        if identity.get("Package") != entry["name"] or identity.get("Version") != entry["version"]:
            raise ValueError("Package name or version differs from release plan")
        native_arch = {"x86_64":"amd64", "i686":"i386", "aarch64":"arm64", "armv7h":"armhf"}[plan["architecture"]]
        if identity.get("Architecture") not in ("all", native_arch):
            raise ValueError("Package architecture differs from release channel")
        target = "packages/" + archive.name
        # Copy the verified bytes into a private staging directory so later
        # changes to source artifacts cannot silently change this release.
        frozen = temporary / archive.name
        frozen.write_bytes(data)
        sig = Path(str(archive) + ".sig").read_bytes()
        frozen_sig = Path(str(frozen) + ".sig")
        frozen_sig.write_bytes(sig)
        verify_package(frozen, Path(plan["public_keyring"]), plan["signer_fingerprint"], gpgv=gpgv)
        files[target], files[target + ".sig"] = frozen, frozen_sig
        packages.append({"name": entry["name"], "version": entry["version"], "target": target,
            "sha256": entry["sha256"], "architecture": identity["Architecture"]})
    if not packages:
        raise ValueError("No packages in release plan")
    # Reject a release whose packages overwrite each other's files or whose
    # dependencies are not represented. `base_packages` names packages that
    # are already installed in the target base and are intentionally not part
    # of this release closure.
    base_packages = plan.get("base_packages", [])
    if not isinstance(base_packages, list) or any(not isinstance(name, str) or not name for name in base_packages):
        raise ValueError("base_packages must be a list of package names")
    try:
        build_manifest([Path(entry["archive"]) for entry in plan["packages"]],
            plan["architecture"], external_packages=set(base_packages))
    except MigrationError as error:
        raise ValueError(f"Package set is not update-safe: {error}") from error
    catalog = temporary / "catalog.json"
    catalog.write_text(json.dumps({"schema": 1, "architecture": plan["architecture"],
        "channel": plan["channel"], "summary": str(plan.get("summary", ""))[:4000], "packages": packages}, indent=2) + "\n")
    files["aether/catalog.json"] = catalog
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plan", "root", "signer-directory", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    root = Metadata.from_file(str(args.root))
    signers = load_signers(args.signer_directory)
    with tempfile.TemporaryDirectory(prefix="aether-release-") as temp:
        files = prepare_files(plan, Path(temp))
        receipt = build_repository(args.output, files, root, signers, version=plan["version"])
    print(f"Verified and staged release version {receipt['version']}; no upload or installation performed")


if __name__ == "__main__":
    main()
