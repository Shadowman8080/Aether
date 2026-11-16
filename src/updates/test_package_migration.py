"""Offline tests for authoritative package ownership and dependency migration."""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from package_migration import (
    MigrationError, apply_migration, build_manifest, check_root, compare_versions,
    inspect_deb, load_generated, load_manifest, manifest_digest, plan_migration,
    rollback_migration, validate_manifest, write_manifest,
)


def _ar_member(name: str, data: bytes) -> bytes:
    header = "%-16s%-12d%-6d%-6d%-8o%-10d`\n" % (name, 0, 0, 0, 0o100644, len(data))
    member = header.encode("ascii") + data
    return member + b"\n" if len(data) % 2 else member


def _tar(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo("./" + name)
            info.size = len(data)
            info.mode = 0o644
            info.mtime = 0
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def make_deb(path: Path, name: str, *, version="1.0-1", architecture="amd64",
             payload=None, depends=None, conffiles=None, scripts=None,
             section="aether-test") -> Path:
    payload = payload or {}
    conffiles = conffiles or []
    scripts = scripts or {}
    fields = [
        f"Package: {name}",
        f"Version: {version}",
        f"Architecture: {architecture}",
        "Maintainer: Aether tests <tests@aether.invalid>",
        f"Section: {section}",
        "Priority: optional",
        "Description: Disposable package migration test",
    ]
    if depends:
        fields.append("Depends: " + depends)
    control_members = {"control": ("\n".join(fields) + "\n").encode()}
    if conffiles:
        control_members["conffiles"] = ("\n".join(conffiles) + "\n").encode()
    for script, data in scripts.items():
        control_members[script] = data
    path.write_bytes(
        b"!<arch>\n"
        + _ar_member("debian-binary", b"2.0\n")
        + _ar_member("control.tar.gz", _tar(control_members))
        + _ar_member("data.tar.gz", _tar(payload))
    )
    return path


def write_root(root: Path, packages: dict[str, dict], extra_files: dict[str, bytes] | None = None):
    (root / "var/lib/dpkg/info").mkdir(parents=True)
    (root / "usr/bin").mkdir(parents=True)
    (root / "usr/lib").mkdir(parents=True)
    (root / "etc").mkdir(parents=True)
    stanzas = []
    for name, package in packages.items():
        files = package["files"]
        for path, data in files.items():
            target = root / path.lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            if path.startswith("/usr/bin/"):
                target.chmod(0o755)
        (root / "var/lib/dpkg/info" / (name + ".list")).write_text(
            "\n".join(files) + "\n", encoding="utf-8")
        stanzas.append(
            f"Package: {name}\nStatus: install ok installed\nVersion: {package.get('version', '1.0-1')}\n"
            f"Architecture: amd64\nSection: aether-synthetic\nMaintainer: Aether synthetic DB\n"
        )
    for path, data in (extra_files or {}).items():
        target = root / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if path.startswith("/usr/bin/"):
            target.chmod(0o755)
    (root / "var/lib/dpkg/status").write_text("\n".join(stanzas), encoding="utf-8")


class PackageMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="aether-migration-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "root"
        self.root.mkdir()
        self.lib_deb = make_deb(self.base / "libfoo_1.0-1_amd64.deb", "libfoo",
            payload={"usr/lib/libfoo.so.1": b"\x7fELFlibrary-one"})
        self.app_deb = make_deb(self.base / "app_1.0-1_amd64.deb", "app",
            depends="libfoo (>= 1.0-1)",
            payload={"usr/bin/app": b"#!/bin/sh\necho app-one\n"},
            scripts={"postinst": b"#!/bin/sh\nexit 0\n"})
        self.manifest = build_manifest([self.lib_deb, self.app_deb], "x86_64")
        write_root(self.root, {
            "libfoo": {"version": "1.0-1", "files": {"/usr/lib/libfoo.so.1": b"\x7fELFlibrary-one"}},
            "app": {"version": "1.0-1", "files": {"/usr/bin/app": b"#!/bin/sh\necho app-one\n"}},
        })

    @unittest.skipUnless(shutil.which("dpkg-deb"), "dpkg-deb is required for this compatibility test")
    def test_real_dpkg_package_is_readable(self):
        """Verify the parser against the real dpkg-deb output, including zstd."""
        tree = self.base / "real-package"
        (tree / "DEBIAN").mkdir(parents=True)
        (tree / "usr/bin").mkdir(parents=True)
        (tree / "DEBIAN/control").write_text(
            "Package: aether-migration-real\nVersion: 1.0-1\nArchitecture: amd64\n"
            "Maintainer: Aether tests <tests@aether.invalid>\nSection: aether-test\n"
            "Priority: optional\nDescription: Real dpkg-deb compatibility fixture\n",
            encoding="utf-8")
        (tree / "usr/bin/aether-migration-real").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(tree / "usr/bin/aether-migration-real", 0o755)
        package = self.base / "aether-migration-real_1.0-1_amd64.deb"
        subprocess.run(["dpkg-deb", "--build", "--root-owner-group", str(tree), str(package)],
            check=True, capture_output=True)
        record = inspect_deb(package)
        self.assertEqual((record["name"], record["version"], record["architecture"]),
            ("aether-migration-real", "1.0-1", "amd64"))
        entry = next(item for item in record["files"] if item["path"] == "/usr/bin/aether-migration-real")
        self.assertEqual((entry["kind"], entry["mode"]), ("file", 0o755))
        self.assertEqual(entry["sha256"], hashlib.sha256(b"#!/bin/sh\nexit 0\n").hexdigest())

    def test_manifest_is_canonical_and_dependency_aware(self):
        self.assertEqual(self.manifest["digest"], manifest_digest(self.manifest))
        self.assertEqual(self.manifest["packages"]["app"]["control"]["Depends"], "libfoo (>= 1.0-1)")
        self.assertEqual(validate_manifest(self.manifest), [])
        output = self.base / "manifest.json"
        write_manifest(self.manifest, output)
        loaded = load_manifest(output)
        self.assertEqual(loaded["digest"], self.manifest["digest"])

    def test_manifest_rejects_missing_dependency(self):
        broken = make_deb(self.base / "broken_1.0-1_amd64.deb", "broken", depends="missing (>= 1)")
        with self.assertRaises(MigrationError):
            build_manifest([broken], "x86_64")

    def test_manifest_rejects_file_ownership_conflict(self):
        one = make_deb(self.base / "one_1.0-1_amd64.deb", "one", payload={"usr/bin/shared": b"one"})
        two = make_deb(self.base / "two_1.0-1_amd64.deb", "two", payload={"usr/bin/shared": b"two"})
        with self.assertRaises(MigrationError):
            build_manifest([one, two], "x86_64")

    def test_manifest_rejects_unsafe_payload_path(self):
        package = make_deb(self.base / "bad_1.0-1_amd64.deb", "bad")
        # Rebuild a package with a traversal member while keeping a valid
        # control archive. This is a malformed artifact, not a parser shortcut.
        bad_data = _tar({"../escape": b"bad"})
        package.write_bytes(
            b"!<arch>\n"
            + _ar_member("debian-binary", b"2.0\n")
            + _ar_member("control.tar.gz", _tar({"control": b"Package: bad\nVersion: 1.0-1\nArchitecture: amd64\nMaintainer: Aether tests\nDescription: bad\n"}))
            + _ar_member("data.tar.gz", bad_data)
        )
        with self.assertRaises(MigrationError):
            inspect_deb(package)

    def test_check_blocks_synthetic_database(self):
        result = check_root(self.root)
        self.assertFalse(result["ready"])
        self.assertEqual(result["synthetic_packages"], ["app", "libfoo"])
        self.assertTrue(any("synthetic package records" in item for item in result["blockers"]))

    def test_check_accepts_migrated_database(self):
        apply_migration(self.root, self.manifest)
        result = check_root(self.root, self.manifest)
        self.assertTrue(result["ready"], result["blockers"])
        self.assertEqual(result["synthetic_packages"], [])
        self.assertIs(result["plan_ready"], True)

    def test_plan_and_apply_migrate_metadata_without_running_scripts(self):
        plan = plan_migration(self.root, self.manifest)
        self.assertTrue(plan["ready"], plan["blockers"])
        self.assertEqual(plan["synthetic_packages"], ["app", "libfoo"])
        receipt = apply_migration(self.root, self.manifest)
        self.assertEqual(receipt["scripts_executed"], False)
        status = (self.root / "var/lib/dpkg/status").read_text()
        self.assertNotIn("aether-synthetic", status)
        self.assertIn("Package: app", status)
        self.assertIn("Depends: libfoo (>= 1.0-1)", status)
        self.assertTrue((self.root / "var/lib/dpkg/info/app.list").is_file())
        self.assertTrue((self.root / "var/lib/dpkg/info/app.md5sums").is_file())
        script = self.root / "var/lib/dpkg/info/app.postinst"
        self.assertTrue(script.is_file())
        self.assertEqual(script.stat().st_mode & 0o777, 0o755)
        self.assertTrue((Path(receipt["backup"]) / "status").is_file())
        rollback_migration(self.root, Path(receipt["backup"]))
        self.assertIn("aether-synthetic", (self.root / "var/lib/dpkg/status").read_text())

    def test_failed_hash_check_prevents_all_changes(self):
        (self.root / "usr/bin/app").write_bytes(b"tampered")
        plan = plan_migration(self.root, self.manifest)
        self.assertFalse(plan["ready"])
        with self.assertRaises(MigrationError):
            apply_migration(self.root, self.manifest)
        self.assertIn("aether-synthetic", (self.root / "var/lib/dpkg/status").read_text())

    def test_unowned_critical_file_blocks_migration(self):
        (self.root / "usr/bin/unowned").write_bytes(b"#!/bin/sh\nexit 0\n")
        (self.root / "usr/bin/unowned").chmod(0o755)
        plan = plan_migration(self.root, self.manifest)
        self.assertIn("/usr/bin/unowned", plan["unowned_critical"])
        self.assertFalse(plan["ready"])

    def test_load_generated_accepts_rules_objects(self):
        rules = self.base / "rules.json"
        rules.write_text(json.dumps({"generated": ["/boot/grub/*.cfg"]}), encoding="utf-8")
        self.assertEqual(load_generated(rules), ("/boot/grub/*.cfg",))
        self.assertEqual(load_generated(None), ())
        with self.assertRaises(MigrationError):
            load_generated(self.base / "missing.json")
        bad = self.base / "bad.json"
        bad.write_text(json.dumps({"generated": ["relative/path"]}), encoding="utf-8")
        with self.assertRaises(MigrationError):
            load_generated(bad)

    def test_generated_files_can_be_declared(self):
        generated = self.root / "boot/grub/grub.cfg"
        generated.parent.mkdir(parents=True)
        generated.write_text("set default=0\n", encoding="utf-8")
        plan = plan_migration(self.root, self.manifest)
        self.assertIn("/boot/grub/grub.cfg", plan["unowned_critical"])
        self.assertFalse(plan["ready"])
        allowed = plan_migration(self.root, self.manifest, generated=("/boot/grub/*.cfg",))
        self.assertTrue(allowed["ready"], allowed["blockers"])
        self.assertEqual(allowed["generated_critical"], ["/boot/grub/grub.cfg"])
        self.assertEqual(allowed["unowned_critical"], [])
        checked = check_root(self.root, self.manifest, generated=("/boot/grub/*.cfg",))
        self.assertEqual(checked["generated_critical"], ["/boot/grub/grub.cfg"])
        self.assertEqual(checked["unowned_critical"], [])

    def test_modified_conffile_is_preserved_and_reported(self):
        conffile = "/etc/app.conf"
        package = make_deb(self.base / "configured_1.0-1_amd64.deb", "configured",
            payload={"usr/bin/configured": b"#!/bin/sh\nexit 0\n", "etc/app.conf": b"default\n"},
            conffiles=["/etc/app.conf"])
        manifest = build_manifest([package], "x86_64")
        self.root = self.base / "configured-root"
        self.root.mkdir()
        write_root(self.root, {
            "configured": {"version": "1.0-1", "files": {
                "/usr/bin/configured": b"#!/bin/sh\nexit 0\n", "/etc/app.conf": b"local\n"}},
        })
        plan = plan_migration(self.root, manifest)
        self.assertTrue(plan["ready"], plan["blockers"])
        self.assertEqual(plan["modified_conffiles"], [conffile])
        receipt = apply_migration(self.root, manifest)
        self.assertIn("local", (self.root / "etc/app.conf").read_text())
        self.assertIn("Conffiles:", (self.root / "var/lib/dpkg/status").read_text())
        self.assertEqual(receipt["modified_conffiles"], [conffile])

    def test_missing_old_package_relationship_blocks(self):
        manifest = build_manifest([self.app_deb], "x86_64", external_packages={"libfoo"})
        plan = plan_migration(self.root, manifest, allow_external=True)
        self.assertIn("libfoo", plan["missing_replacements"])
        self.assertFalse(plan["ready"])

    @unittest.skipIf(os.name == "nt", "runtime imports POSIX fcntl")
    def test_runtime_rejects_empty_package_database(self):
        from unittest.mock import patch
        import runtime
        with patch("runtime.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")):
            with self.assertRaisesRegex(RuntimeError, "no installed package records"):
                runtime.package_database_ready()

    @unittest.skipIf(os.name == "nt", "runtime imports POSIX fcntl")
    def test_runtime_rejects_synthetic_package_database(self):
        from unittest.mock import patch
        import runtime
        output = "ii\tsynthetic-package\taether-synthetic\tAether synthetic DB\n"
        with patch("runtime.subprocess.run", return_value=subprocess.CompletedProcess([], 0, output, "")):
            with self.assertRaisesRegex(RuntimeError, "Package ownership migration is required"):
                runtime.package_database_ready()

    def test_armv7h_release_alias_is_supported(self):
        package = make_deb(self.base / "arm_1.0-1_armhf.deb", "arm",
            architecture="armhf", payload={"usr/bin/arm": b"#!/bin/sh\nexit 0\n"})
        manifest = build_manifest([package], "armv7h")
        self.assertEqual(manifest["native_architecture"], "armhf")
        self.assertEqual(validate_manifest(manifest), [])

    def test_version_comparison_matches_debian_ordering(self):
        self.assertLess(compare_versions("1.0-1", "1.0-2"), 0)
        self.assertEqual(compare_versions("1:1.0-1", "1.0-1"), 1)
        self.assertLess(compare_versions("1.0~rc1-1", "1.0-1"), 0)
        self.assertGreater(compare_versions("1.0+git2-1", "1.0+git1-1"), 0)

    def test_manifest_digest_tamper_rejected(self):
        tampered = json.loads(json.dumps(self.manifest))
        tampered["packages"]["app"]["version"] = "9.9-1"
        path = self.base / "tampered.json"
        path.write_text(json.dumps(tampered), encoding="utf-8")
        with self.assertRaises(MigrationError):
            load_manifest(path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
