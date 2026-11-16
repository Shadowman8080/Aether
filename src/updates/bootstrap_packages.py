#!/usr/bin/env python3
"""Derive real dpkg payloads from a verified Aether image root.

Aether's base is Linux From Scratch / BLFS built by jhalfs, so its components
were never installed by a package manager and no `.deb` payloads exist to
migrate from. This rebuilds a package set from the shipped image root plus the
build's own install records, and verifies every payload byte-for-byte against
that root.

Provenance is recorded, not invented. A path is packaged only when a build
record names it for that component; a path with no record is reported as
unowned instead of being assigned to a package. Two components claiming the
same path is an ownership conflict and stays unpackaged unless a reviewed
decision in build/apt/package-rules.json names the owner. Files generated on
the target are never claimed by any package.

`plan` is read-only and reports what the set would cover. `build` materialises
the `.deb` archives; only then can `package_migration.py build` create a
manifest from real payloads.
"""
from __future__ import annotations

import argparse
import fnmatch
import glob
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

from inventory import PREFIXES, inside

SCHEMA = 1
KIND = "aether-bootstrap-plan"
NATIVE_ARCHITECTURE = "amd64"
MAINTAINER = "Aether Linux developers <packages@aether.invalid>"
SECTION = "aether-bootstrap"
VERSION = re.compile(r"[0-9][A-Za-z0-9.+:~_-]{0,127}\Z")
RULES_SCHEMA = 1
DEFAULT_RULES = Path(__file__).resolve().parents[2] / "build/apt/package-rules.json"


class BootstrapError(Exception):
    """A plan or payload cannot be produced safely."""


def load_rules(path: Path | None = None) -> dict:
    """Read the single reviewed source for ownership, overrides and packaging."""
    source = Path(path) if path is not None else DEFAULT_RULES
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except OSError as error:
        raise BootstrapError(f"Cannot read package rules {source}: {error}") from error
    except json.JSONDecodeError as error:
        raise BootstrapError(f"Package rules {source} are not valid JSON: {error}") from error
    if not isinstance(data, dict) or data.get("schema") != RULES_SCHEMA:
        raise BootstrapError(f"Package rules schema in {source} is unsupported")
    patterns = data.get("patterns")
    if not isinstance(patterns, dict) or not patterns:
        raise BootstrapError(f"Package rules in {source} contain no component patterns")
    generated = data.get("generated", [])
    if not isinstance(generated, list) or any(
            not isinstance(item, str) or not item.startswith("/") for item in generated):
        raise BootstrapError(f"Generated-file patterns in {source} must be absolute paths")
    overrides = data.get("overrides", {})
    prefixes = data.get("override_prefixes", [])
    if not isinstance(overrides, dict) or any(
            not isinstance(key, str) or not isinstance(value, str) for key, value in overrides.items()):
        raise BootstrapError(f"Ownership overrides in {source} must map paths to package names")
    if not isinstance(prefixes, list) or any(
            not isinstance(pair, list) or len(pair) != 2 for pair in prefixes):
        raise BootstrapError(f"Ownership prefix overrides in {source} must be [prefix, owner] pairs")
    rules = {
        "generated": tuple(generated),
        "overrides": dict(overrides),
        "override_prefixes": tuple((pair[0], pair[1]) for pair in prefixes),
        "patterns": {},
    }
    for name, entry in patterns.items():
        if not isinstance(entry, dict):
            raise BootstrapError(f"Component rule for {name} must be an object")
        values = entry.get("patterns", [])
        if not isinstance(values, list) or any(
                not isinstance(value, str) or not value.startswith("/") for value in values):
            raise BootstrapError(f"Component rule for {name} must list absolute patterns")
        rules["patterns"][name] = (entry.get("version", ""), list(values))
    return rules


RULES = load_rules()
GENERATED = RULES["generated"]
OVERRIDES = RULES["overrides"]
OVERRIDE_PREFIXES = RULES["override_prefixes"]
PATTERN_SETS = RULES["patterns"]


def sanitize(name: str) -> str:
    name = name.lower().replace("_", "-")
    name = re.sub(r"[^a-z0-9+.\-]", "-", name)
    name = re.sub(r"-+", "-", name).strip("-")
    if not name or not name[0].isalnum():
        raise BootstrapError(f"Invalid component name: {name!r}")
    return name


def normalise_version(value: str) -> str:
    """dpkg requires a version that starts with a digit and carries a revision."""
    version = re.sub(r"\s+", "", value or "")
    if not version:
        version = "1.0"
    if not version[0].isdigit():
        version = "0." + version
    if not version.endswith("aether1"):
        version += "-1aether1"
    if not VERSION.fullmatch(version):
        raise BootstrapError(f"Invalid version: {version!r}")
    return version


_SKIP_TOKENS = {"install", "sh", "libtool", "cd", "&&", "{", "}", "||", "rm",
                "-c", "--mode=install", "--mode=relink", "--silent"}


def _basename_ok(token: str) -> str | None:
    token = token.strip("'\"")
    if not token or token.startswith("-") or token.startswith("/"):
        return None
    if token in _SKIP_TOKENS or "=" in token or re.fullmatch(r"\d+", token):
        return None
    return os.path.basename(token)


def install_paths(line: str, root: Path) -> set[str]:
    """Return the absolute paths an install-ish build log line writes."""
    out: set[str] = set()
    match = re.match(r"^-- (?:Installing|Up-to-date): (/.+?)\s*$", line)
    if match:
        return {match.group(1)}
    if line.startswith("Installing "):
        match = re.search(r"\bto (/\S+)\s*$", line)
        if match:
            destination = match.group(1)
            source = re.match(r"Installing (.*?) to /\S+\s*$", line)
            if source and (root / destination.lstrip("/")).is_dir():
                base = os.path.basename(source.group(1).strip().rstrip("/"))
                if base:
                    return {destination.rstrip("/") + "/" + base}
            return {destination}
    if "ln -s" in line:
        directory = re.search(r"\(cd (\S+) &&", line)
        base = directory.group(1) if directory else None
        for link in re.finditer(r"ln -s(?:\s+-\S+)*\s+(\S+)\s+([^\s;|]+)", line):
            target = link.group(2).strip(";")
            if target.startswith("/"):
                out.add(target)
            elif base:
                out.add(base.rstrip("/") + "/" + target)
        if out:
            return out
    match = re.search(r"\bcommon\.(?:copy|link)\s+(\S+)\s*$", line)
    if match:
        path = match.group(1).strip(";")
        if path.startswith("/"):
            out.add(path)
        return out
    match = re.search(r"\bcopying \S+ -> (/\S+)", line)
    if match:
        return {match.group(1)}
    if ("/usr/bin/install" in line or line.startswith("libtool: install:")
            or ("libtool" in line and "--mode=install" in line)):
        text = re.sub(r"[;})\s]+$", "", line.rstrip()).replace("\\", "")
        tokens = text.split()
        quoted = re.search(r"'([^']+)'\s*$", text)
        absolute = [token.strip("'\"") for token in tokens
                    if token.strip("'\"").startswith("/")
                    and not token.startswith("/usr/bin/install")
                    and not token.startswith("/bin/sh")]
        if quoted:
            destination = quoted.group(1)
            if not destination.startswith("/"):
                return out
            if destination.endswith("/") or (root / destination.lstrip("/")).is_dir():
                for token in tokens[:-1]:
                    base = _basename_ok(token)
                    if base:
                        out.add(destination.rstrip("/") + "/" + base)
            else:
                out.add(destination)
        elif absolute:
            out.add(absolute[-1])
    return out


def _versions(path: Path | None) -> dict[str, str]:
    if path is None or not Path(path).is_file():
        return {}
    text = Path(path).read_text(encoding="latin-1", errors="replace")
    result = {}
    for match in re.finditer(r"<package>\s*<name>([^<]+)</name>\s*<version>([^<]*)</version>", text):
        try:
            result[sanitize(match.group(1))] = match.group(2)
        except BootstrapError:
            continue
    return result


def collect(root: Path, *, lfs_files: Path | None = None, logs: Path | None = None,
            instpkg: Path | None = None) -> dict[str, dict]:
    """Map component name to the paths its build records claim."""
    root = Path(root)
    versions = _versions(instpkg)
    packages: dict[str, dict] = {}

    def component(name: str) -> dict:
        clean = sanitize(name)
        record = packages.get(clean)
        if record is None:
            record = packages[clean] = {
                "name": clean, "version": versions.get(clean, ""),
                "source": "", "paths": set(),
            }
        return record

    if lfs_files and Path(lfs_files).is_dir():
        for item in sorted(Path(lfs_files).iterdir()):
            match = re.match(r"\d+-(.+)$", item.name)
            if not match:
                continue
            record = component(match.group(1))
            record["source"] = "lfs"
            for line in item.read_text(encoding="utf-8", errors="replace").splitlines():
                path = line.split("\t", 1)[0].strip()
                if path.startswith("/"):
                    record["paths"].add(path)

    archive_version = re.compile(r"[-_](\d+\.\d+(?:\.\d+)*)\.(?:tar|tgz|txz|zip)")
    if logs and Path(logs).is_dir():
        for item in sorted(Path(logs).glob("*.log")):
            record = component(item.stem)
            if not record["source"]:
                record["source"] = "desktop"
            found = None
            for line in item.read_text(encoding="utf-8", errors="replace").splitlines():
                record["paths"].update(install_paths(line.rstrip("\n"), root))
                if found is None:
                    match = archive_version.search(line)
                    if match:
                        found = match.group(1)
            if found and not record["version"]:
                record["version"] = found

    for name, (version, patterns) in PATTERN_SETS.items():
        record = component(name)
        if not record["source"]:
            record["source"] = "recorded-pattern" if version else "base-pattern"
        if version and not record["version"]:
            record["version"] = version
        for pattern in patterns:
            for found in glob.glob(str(root) + pattern, recursive=True):
                path = Path(found)
                logical = "/" + path.relative_to(root).as_posix()
                if path.is_symlink() or path.is_file():
                    record["paths"].add(logical)
    return packages


def critical_files(root: Path) -> dict[str, str]:
    """Critical runtime files, using the same scope as inventory.audit."""
    root = Path(root).resolve(strict=True)
    seen: dict[str, str] = {}
    for prefix in PREFIXES:
        try:
            start = inside(root, prefix)
        except ValueError:
            continue
        if not start.is_dir() or start.is_symlink():
            continue
        for base, directories, entries in os.walk(start, followlinks=False):
            directories[:] = sorted(d for d in directories if not (Path(base) / d).is_symlink())
            for name in sorted(entries):
                path = Path(base) / name
                if path.is_symlink() or not path.is_file():
                    continue
                logical = "/" + path.relative_to(root).as_posix()
                if logical in seen:
                    continue
                info = path.stat()
                try:
                    with path.open("rb") as stream:
                        magic = stream.read(4)
                except OSError:
                    # An unreadable file cannot be classified; count it as critical.
                    seen[logical] = ""
                    continue
                if magic.startswith(b"\x7fELF") or info.st_mode & 0o111 or logical.startswith("/boot/"):
                    seen[logical] = ""
    return seen


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _is_elf(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            return stream.read(4) == b"\x7fELF"
    except OSError:
        return False


def _needed_sonames(path: Path, readelf: str) -> set[str]:
    result = subprocess.run([readelf, "-d", str(path)], capture_output=True, text=True)
    if result.returncode != 0:
        return set()
    return set(re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", result.stdout))


def _generated(path: str) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in GENERATED)


def _behind_symlink(root: Path, logical: str) -> bool:
    """True when a path is only reachable through a symlinked directory.

    Build records list both a symlink and what it points at. Packaging the
    target again under the link's path duplicates the payload and can write
    through the link, so descendants of symlinked directories are not claimed.
    """
    parts = [part for part in PurePosixPath(logical).parts if part != "/"]
    current = root
    for part in parts[:-1]:
        current = current / part
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
    return False


def _reviewed_owner(path: str) -> str | None:
    if path in OVERRIDES:
        return OVERRIDES[path]
    for prefix, owner in OVERRIDE_PREFIXES:
        if path.startswith(prefix):
            return owner
    return None


def make_plan(root: Path, components: dict[str, dict]) -> dict:
    """Resolve claimed paths against the root and report every gap."""
    root = Path(root).resolve(strict=True)
    claims: dict[str, set[str]] = {}
    missing: list[dict] = []
    behind_symlink: list[str] = []
    for name in sorted(components):
        for logical in sorted(components[name]["paths"]):
            if not logical.startswith("/"):
                continue
            if ".." in PurePosixPath(logical).parts:
                raise BootstrapError(f"Unsafe recorded path in {name}: {logical!r}")
            if _generated(logical):
                continue
            if _behind_symlink(root, logical):
                behind_symlink.append(logical)
                continue
            path = root / logical.lstrip("/")
            try:
                info = path.lstat()
            except OSError:
                missing.append({"package": name, "path": logical})
                continue
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):
                continue
            claims.setdefault(logical, set()).add(name)

    conflicts = []
    for path, names in sorted(claims.items()):
        if len(names) < 2:
            continue
        owner = _reviewed_owner(path)
        if owner and owner in names:
            claims[path] = {owner}
            continue
        conflicts.append({"path": path, "packages": sorted(names)})
    conflicted = {item["path"] for item in conflicts}

    packages = []
    unreadable: list[dict] = []
    for name in sorted(components):
        record = components[name]
        files = []
        for logical in sorted(record["paths"]):
            if logical not in claims or logical in conflicted or name not in claims[logical]:
                continue
            path = root / logical.lstrip("/")
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                files.append({"path": logical, "kind": "symlink", "target": os.readlink(path)})
                continue
            try:
                digest = _digest(path)
            except OSError as error:
                unreadable.append({"package": name, "path": logical, "reason": error.strerror or str(error)})
                continue
            entry = {
                "path": logical, "kind": "file", "sha256": digest,
                "mode": stat.S_IMODE(info.st_mode), "bytes": info.st_size,
            }
            if logical.startswith("/etc/"):
                entry["conffile"] = True
            files.append(entry)
        packages.append({
            "name": name, "version": normalise_version(record["version"]),
            "source": record["source"] or "base-pattern", "files": files,
        })

    critical = critical_files(root)
    covered = {entry["path"] for package in packages for entry in package["files"]}
    generated_files = sorted(path for path in critical if _generated(path))
    unowned = sorted(set(critical) - covered - set(generated_files))
    return {
        "schema": SCHEMA,
        "kind": KIND,
        "root": str(root),
        "architecture": NATIVE_ARCHITECTURE,
        "packages": packages,
        "ownership_conflicts": conflicts,
        "missing_recorded": missing,
        "unreadable": unreadable,
        "generated": generated_files,
        "behind_symlink": {"count": len(behind_symlink), "sample": behind_symlink[:10]},
        "unowned_critical": unowned,
        "missing_critical": sorted({item["path"] for item in missing} & set(critical)),
        "summary": {
            "components": len(packages),
            "packages_with_payload": sum(1 for package in packages if package["files"]),
            "payload_files": len(covered),
            "critical_files": len(critical),
            "unowned_critical": len(unowned),
            "ownership_conflicts": len(conflicts),
            "missing_recorded": len(missing),
            "missing_critical": len(sorted({item["path"] for item in missing} & set(critical))),
            "unreadable": len(unreadable),
            "generated": len(generated_files),
            "behind_symlink": len(behind_symlink),
            "ready": not conflicts and not unowned and not unreadable,
        },
    }


def build_packages(root: Path, plan: dict, output: Path, *, compression: str = "zstd:3") -> dict:
    """Write reviewed payloads to .deb archives with dpkg-deb."""
    root = Path(root).resolve(strict=True)
    output = Path(output)
    if plan.get("kind") != KIND or plan.get("schema") != SCHEMA:
        raise BootstrapError("Plan is not a bootstrap package plan")
    if output.exists():
        raise BootstrapError(f"Refusing to overwrite package output: {output}")
    dpkg_deb = shutil.which("dpkg-deb")
    if not dpkg_deb:
        raise BootstrapError("dpkg-deb is required to build packages")
    if not re.fullmatch(r"[a-z]+:[0-9]+", compression):
        raise BootstrapError("Compression must look like zstd:3 or gzip:6")
    algorithm, level = compression.split(":")
    readelf = shutil.which("readelf")
    owners: dict[str, str] = {}
    sonames: dict[str, str] = {}
    for package in plan["packages"]:
        for entry in package["files"]:
            owners[entry["path"]] = package["name"]
            sonames.setdefault(PurePosixPath(entry["path"]).name, entry["path"])
    output.mkdir(parents=True)
    built = []
    for package in plan["packages"]:
        files = package["files"]
        if not files:
            continue
        depends: set[str] = set()
        unresolved: set[str] = set()
        if readelf:
            for entry in files:
                if entry["kind"] != "file":
                    continue
                if not (entry["mode"] & 0o111 or ".so" in entry["path"]):
                    continue
                source = root / entry["path"].lstrip("/")
                if not _is_elf(source):
                    continue
                for soname in _needed_sonames(source, readelf):
                    owner = owners.get(sonames.get(soname, ""))
                    if owner and owner != package["name"]:
                        depends.add(owner)
                    elif not owner:
                        unresolved.add(soname)
        stage = Path(tempfile.mkdtemp(prefix="stage-", dir=output))
        try:
            for entry in files:
                destination = stage / entry["path"].lstrip("/")
                destination.parent.mkdir(parents=True, exist_ok=True)
                source = root / entry["path"].lstrip("/")
                if entry["kind"] == "symlink":
                    if os.readlink(source) != entry["target"]:
                        raise BootstrapError(f"Symlink changed since the plan: {entry['path']}")
                    os.symlink(entry["target"], destination)
                    continue
                if _digest(source) != entry["sha256"]:
                    raise BootstrapError(f"Payload changed since the plan: {entry['path']}")
                shutil.copy2(source, destination)
                os.chmod(destination, entry["mode"])
            control = stage / "DEBIAN"
            control.mkdir()
            installed = max(1, sum(entry.get("bytes", 0) for entry in files) // 1024)
            fields = [
                f"Package: {package['name']}",
                f"Version: {package['version']}",
                f"Architecture: {NATIVE_ARCHITECTURE}",
                f"Maintainer: {MAINTAINER}",
                f"Section: {SECTION}",
                "Priority: optional",
                f"Installed-Size: {installed}",
                "Description: Source-built component repackaged from the verified Aether image",
            ]
            if depends:
                fields.insert(6, "Depends: " + ", ".join(sorted(depends)))
            (control / "control").write_text("\n".join(fields) + "\n", encoding="utf-8")
            conffiles = [entry["path"] for entry in files if entry.get("conffile")]
            if conffiles:
                (control / "conffiles").write_text("\n".join(sorted(conffiles)) + "\n", encoding="utf-8")
            archive = output / f"{package['name']}_{package['version']}_{NATIVE_ARCHITECTURE}.deb"
            subprocess.run([dpkg_deb, "--build", "--root-owner-group",
                            f"-Z{algorithm}", f"-z{level}", str(stage), str(archive)],
                           check=True, stdout=subprocess.DEVNULL)
            built.append({
                "name": package["name"], "version": package["version"],
                "archive": archive.name, "sha256": _digest(archive),
                "files": len(files), "conffiles": len(conffiles),
                "source": package["source"], "depends": sorted(depends),
                "unresolved_sonames": sorted(unresolved)[:20],
            })
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    return {
        "schema": SCHEMA,
        "kind": "aether-bootstrap-report",
        "root": str(root),
        "packages": built,
        "dependency_tool": readelf,
        "unowned_critical": plan.get("unowned_critical", []),
        "ownership_conflicts": plan.get("ownership_conflicts", []),
        "ready": plan.get("summary", {}).get("ready", False),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("plan", help="report the package set a root would produce")
    make.add_argument("--root", type=Path, required=True)
    make.add_argument("--lfs-files", type=Path)
    make.add_argument("--logs", type=Path)
    make.add_argument("--instpkg", type=Path)
    make.add_argument("--output", type=Path, required=True)
    make.add_argument("--fail-on-unowned", action="store_true")
    build = sub.add_parser("build", help="write .deb payloads from a reviewed plan")
    build.add_argument("--root", type=Path, required=True)
    build.add_argument("--plan", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--compression", default="zstd:3")
    args = parser.parse_args()
    try:
        if args.command == "plan":
            components = collect(args.root, lfs_files=args.lfs_files,
                                 logs=args.logs, instpkg=args.instpkg)
            plan = make_plan(args.root, components)
            if args.output.exists():
                raise BootstrapError(f"Refusing to overwrite plan: {args.output}")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(plan["summary"]))
            if args.fail_on_unowned and not plan["summary"]["ready"]:
                return 2
            return 0
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        report = build_packages(args.root, plan, args.output, compression=args.compression)
        report_path = args.output / "bootstrap-report.json"
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"packages": len(report["packages"]), "ready": report["ready"]}))
        return 0
    except BootstrapError as error:
        print(f"bootstrap packages: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
