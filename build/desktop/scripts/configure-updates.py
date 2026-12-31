#!/usr/bin/env python3
"""Install Aether's signed-update client, pinned trust and units into an offline root.

Runs inside the Aether chroot after the desktop is installed. Sources come from
/recipes/updates/trust (public trust only; never private keys), /recipes/updates/app
(deployed copies of src/updates) and the staged dependency directory mounted at
/run/updates-vendor (default; override with AETHER_UPDATES_VENDOR_DIR).

The same script can populate a package staging root when --root, --source and
--vendor are supplied. Private signing keys and R2 credentials must never be
under --source or --vendor.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import stat
from pathlib import Path

FINGERPRINT = re.compile(r"(?:[A-Fa-f0-9]{40}|[A-Fa-f0-9]{64})\Z")
MODULES = ("client.py", "repository.py", "package_signing.py", "release.py", "runtime.py",
           "slots.py", "make_root.py", "inventory.py", "package_migration.py")
UNITS = ("aether-update-check.service", "aether-update-check.timer", "aether-system-health.service")


def fail(message):
    raise SystemExit("configure-updates: " + message)


def own_tree(path: Path):
    for current, directories, files in os.walk(path):
        os.chown(current, 0, 0)
        for name in directories + files:
            os.chown(os.path.join(current, name), 0, 0, follow_symlinks=False)


def install_bytes(source: Path, target: Path, mode: int):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        target.unlink()
    data = source.read_bytes()
    target.write_bytes(data)
    target.chmod(mode)
    os.chown(target, 0, 0)


def install_text(source: Path, target: Path, mode: int):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        target.unlink()
    data = source.read_bytes().replace(b"\r\n", b"\n")
    target.write_bytes(data)
    target.chmod(mode)
    os.chown(target, 0, 0)


def write_text(target: Path, content: str, mode: int):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        target.unlink()
    target.write_text(content)
    target.chmod(mode)
    os.chown(target, 0, 0)


def enable_unit(root: Path, unit: str, target: str):
    wants = root / "etc/systemd/system" / target
    wants.mkdir(parents=True, exist_ok=True)
    link = wants / unit
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to("../" + unit)
    os.chown(link, 0, 0, follow_symlinks=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/"))
    parser.add_argument("--source", type=Path, default=Path("/recipes/updates"))
    parser.add_argument("--vendor", type=Path,
                        default=Path(os.environ.get("AETHER_UPDATES_VENDOR_DIR", "/run/updates-vendor")))
    parser.add_argument("--enable-services", action="store_true",
                        help="enable the check timer and health unit even in a staging root")
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    source = args.source.resolve(strict=True)
    vendor = args.vendor.resolve(strict=True)
    if root == Path("/") and not any(
            line in ("ID=aether", 'ID="aether"') for line in Path("/etc/os-release").read_text().splitlines()):
        fail("not an Aether root")
    if root != Path("/") and not any(
            line in ("ID=aether", 'ID="aether"') for line in (root / "etc/os-release").read_text().splitlines()):
        fail("target is not an Aether root")
    app = source / "app"
    trust = source / "trust"
    required = [*(app / name for name in MODULES), app / "aether-recovery",
                app / "notify.py", trust / "repository.json", trust / "trusted-root.json",
                trust / "package-signers.gpg", trust / "ca-certificates.crt"]
    missing = [str(p) for p in required if p.is_symlink() or not p.is_file()]
    if missing:
        fail("missing update source files: " + ", ".join(missing))
    if not vendor.is_dir():
        fail("update dependency directory is missing: " + str(vendor))
    for name in MODULES:
        ast.parse((app / name).read_text(encoding="utf-8"))
    for name in ("aether-recovery", "aether-system-admin", "notify.py"):
        if (app / name).is_file():
            ast.parse((app / name).read_text(encoding="utf-8"))
    config = json.loads((trust / "repository.json").read_text(encoding="utf-8"))
    if set(config) != {"url", "channel", "package_fingerprint"}:
        fail("repository.json has unexpected fields")
    if config["url"] != "https://updates.aetherlinux.org/aether":
        fail("repository.json URL does not match the configured Aether update server")
    if config["channel"] != "development":
        fail("repository.json channel must be development for this build")
    if not FINGERPRINT.fullmatch(config["package_fingerprint"]):
        fail("repository.json has an invalid package-signing fingerprint")
    root_metadata = json.loads((trust / "trusted-root.json").read_text(encoding="utf-8"))
    if not isinstance(root_metadata.get("signed"), dict) or root_metadata["signed"].get("_type") != "root":
        fail("trusted-root.json is not a TUF root")
    if not root_metadata.get("signatures"):
        fail("trusted-root.json has no signatures")
    if not (trust / "ca-certificates.crt").read_text(encoding="utf-8").startswith("-----BEGIN CERTIFICATE-----"):
        fail("ca-certificates.crt is not a PEM certificate bundle")

    lib = root / "usr/lib/aether-updates"
    if lib.exists():
        shutil.rmtree(lib)
    lib.mkdir(parents=True, mode=0o755)
    for name in MODULES:
        install_text(app / name, lib / name, 0o644)
    shutil.copytree(vendor, lib / "vendor",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for p in (lib / "vendor").rglob("*"):
        if p.is_symlink():
            fail("vendor directory must not contain symlinks")
        p.chmod(0o755 if p.is_dir() or ".so" in p.name else 0o644)
    own_tree(lib)

    install_text(app / "aether-recovery", root / "usr/bin/aether-recovery", 0o755)
    write_text(root / "usr/bin/aether-update", """#!/usr/bin/python3
import os
import sys
os.environ.setdefault('SSL_CERT_FILE', '/etc/ssl/certs/ca-certificates.crt')
sys.path[:0] = ['/usr/lib/aether-updates', '/usr/lib/aether-updates/vendor']
from runtime import main
if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('Update operation stopped:', str(error), file=sys.stderr)
        sys.exit(1)
""", 0o755)
    write_text(root / "usr/bin/aether-signing-setup", """#!/usr/bin/python3
import runpy
import sys
sys.path[:0] = ['/usr/lib/aether-updates', '/usr/lib/aether-updates/vendor']
runpy.run_path('/usr/lib/aether-updates/make_root.py', run_name='__main__')
""", 0o755)
    install_text(app / "notify.py", root / "usr/libexec/aether-update-notify", 0o755)
    if (app / "aether-system-admin").is_file():
        install_text(app / "aether-system-admin", root / "usr/libexec/aether-system-admin", 0o755)

    units = root / "etc/systemd/system"
    for unit in UNITS:
        install_text(app / unit, units / unit, 0o644)
    install_text(app / "aether-update-notify.desktop",
                 root / "etc/xdg/autostart/aether-update-notify.desktop", 0o644)

    etc = root / "etc/aether-updates"
    etc.mkdir(parents=True, mode=0o755, exist_ok=True)
    install_bytes(trust / "trusted-root.json", etc / "trusted-root.json", 0o644)
    install_bytes(trust / "package-signers.gpg", etc / "package-signers.gpg", 0o644)
    install_bytes(trust / "repository.json", etc / "repository.json", 0o644)
    own_tree(etc)
    ca_bundle = root / "etc/ssl/certs/ca-certificates.crt"
    install_bytes(trust / "ca-certificates.crt", ca_bundle, 0o644)

    docs = root / "usr/share/doc/aether-updates"
    docs.mkdir(parents=True, mode=0o755, exist_ok=True)
    for name in ("README.md", "LOCAL-KEY-SETUP.md"):
        if (app / name).is_file():
            install_text(app / name, docs / name, 0o644)
    write_text(docs / "policy.json", json.dumps({
        "automatic_checks": True,
        "automatic_installation": False,
        "automatic_restart": False,
        "repository": config["url"],
        "channel": config["channel"],
    }, indent=2) + "\n", 0o644)
    own_tree(docs)

    package_ready = ((root / "usr/bin/dpkg").is_file()
                     and (root / "var/lib/dpkg/status").is_file())
    if args.enable_services or package_ready:
        enable_unit(root, "aether-update-check.timer", "timers.target.wants")
        enable_unit(root, "aether-system-health.service", "graphical.target.wants")
    else:
        print("configure-updates: dpkg package database is absent; update timer is not enabled.")
    print("Aether updates configured for", config["url"], "channel", config["channel"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
