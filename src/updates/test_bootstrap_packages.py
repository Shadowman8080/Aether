"""Offline tests for deriving real dpkg payloads from a verified image root."""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from bootstrap_packages import (
    DEFAULT_RULES, BootstrapError, build_packages, collect, install_paths,
    load_rules, make_plan, normalise_version, sanitize,
)
from package_migration import inspect_deb


def write(path: Path, data: bytes = b"", mode: int = 0o644) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.chmod(path, mode)
    return path


class BootstrapPackagesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        self.root = self.base / "root"
        self.lfs = self.base / "installed-files"
        self.logs = self.base / "logs"
        for path in (self.root, self.lfs, self.logs):
            path.mkdir(parents=True, exist_ok=True)

    def test_rules_come_from_the_shared_source(self) -> None:
        self.assertTrue(DEFAULT_RULES.is_file(), DEFAULT_RULES)
        rules = load_rules()
        self.assertIn("grub", rules["patterns"])
        self.assertIn("/boot/grub/**", rules["patterns"]["grub"][1])
        self.assertIn("/etc/ld.so.cache", rules["generated"])
        self.assertIn("/usr/bin/lpunlock", rules["overrides"])
        with self.assertRaises(BootstrapError):
            load_rules(self.base / "missing.json")

    def test_sanitize_and_versions(self) -> None:
        self.assertEqual(sanitize("KDE_Framework"), "kde-framework")
        self.assertEqual(normalise_version("6.3.6"), "6.3.6-1aether1")
        self.assertEqual(normalise_version(""), "1.0-1aether1")
        self.assertEqual(normalise_version("v2.1"), "0.v2.1-1aether1")
        with self.assertRaises(BootstrapError):
            sanitize("--")

    def test_install_paths_reads_build_logs(self) -> None:
        (self.root / "usr/bin").mkdir(parents=True)
        self.assertEqual(install_paths("-- Installing: /usr/lib/libx.so.1", self.root),
                         {"/usr/lib/libx.so.1"})
        self.assertEqual(install_paths("Installing usr/bin/tool to /usr/bin", self.root),
                         {"/usr/bin/tool"})
        self.assertEqual(
            install_paths("/usr/bin/install -c -m 644 'header.h' '/usr/include/header.h'", self.root),
            {"/usr/include/header.h"})
        self.assertEqual(install_paths("common.copy /usr/lib/libz.so", self.root),
                         {"/usr/lib/libz.so"})

    def test_collect_merges_lists_logs_and_patterns(self) -> None:
        write(self.root / "usr/bin/base-tool", mode=0o755)
        write(self.root / "usr/lib/libkde.so.1", mode=0o644)
        write(self.root / "boot/vmlinuz-6.1", mode=0o644)
        (self.lfs / "801-base").write_text("/usr/bin/base-tool\t10\troot:root\t755\t\n")
        (self.logs / "kde.log").write_text("-- Installing: /usr/lib/libkde.so.1\n")
        packages = collect(self.root, lfs_files=self.lfs, logs=self.logs)
        self.assertIn("/usr/bin/base-tool", packages["base"]["paths"])
        self.assertEqual(packages["base"]["source"], "lfs")
        self.assertIn("/usr/lib/libkde.so.1", packages["kde"]["paths"])
        self.assertIn("/boot/vmlinuz-6.1", packages["kernel"]["paths"])

    def test_plan_reports_unowned_critical_files(self) -> None:
        write(self.root / "usr/bin/base-tool", b"\x7fELF", mode=0o755)
        write(self.root / "usr/bin/orphan", b"\x7fELF", mode=0o755)
        write(self.root / "usr/share/doc/readme", b"text", mode=0o644)
        (self.lfs / "801-base").write_text("/usr/bin/base-tool\t4\troot:root\t755\t\n")
        plan = make_plan(self.root, collect(self.root, lfs_files=self.lfs))
        self.assertEqual(plan["unowned_critical"], ["/usr/bin/orphan"])
        self.assertEqual(plan["summary"]["critical_files"], 2)
        self.assertFalse(plan["summary"]["ready"])
        self.assertNotIn("/usr/share/doc/readme",
                         {entry["path"] for p in plan["packages"] for entry in p["files"]})

    def test_plan_marks_conffiles_and_conflicts(self) -> None:
        write(self.root / "etc/base.conf", b"a=1\n")
        write(self.root / "usr/bin/shared", mode=0o755)
        (self.lfs / "801-base").write_text(
            "/etc/base.conf\t4\troot:root\t644\t\n/usr/bin/shared\t1\troot:root\t755\t\n")
        (self.lfs / "802-other").write_text("/usr/bin/shared\t1\troot:root\t755\t\n")
        plan = make_plan(self.root, collect(self.root, lfs_files=self.lfs))
        self.assertEqual(len(plan["ownership_conflicts"]), 1)
        self.assertEqual(plan["ownership_conflicts"][0]["path"], "/usr/bin/shared")
        files = {entry["path"]: entry for package in plan["packages"] for entry in package["files"]}
        self.assertTrue(files["/etc/base.conf"].get("conffile"))
        self.assertNotIn("/usr/bin/shared", files)
        self.assertFalse(plan["summary"]["ready"])

    def test_unsafe_recorded_path_is_rejected(self) -> None:
        (self.lfs / "801-base").write_text("/usr/../../etc/shadow\t1\troot:root\t640\t\n")
        with self.assertRaises(BootstrapError):
            make_plan(self.root, collect(self.root, lfs_files=self.lfs))

    def test_build_writes_real_payloads(self) -> None:
        if not shutil.which("dpkg-deb"):
            self.skipTest("dpkg-deb is not installed")
        write(self.root / "usr/bin/base-tool", b"\x7fELF payload", mode=0o755)
        os.symlink("base-tool", self.root / "usr/bin/base-link")
        (self.lfs / "801-base").write_text(
            "/usr/bin/base-tool\t12\troot:root\t755\t\n/usr/bin/base-link\t0\troot:root\t777\t\n")
        plan = make_plan(self.root, collect(self.root, lfs_files=self.lfs))
        output = self.base / "packages"
        report = build_packages(self.root, plan, output)
        self.assertEqual(len(report["packages"]), 1)
        archive = output / report["packages"][0]["archive"]
        package = inspect_deb(archive)
        self.assertEqual(package["name"], "base")
        entries = {entry["path"]: entry for entry in package["files"]}
        self.assertEqual(entries["/usr/bin/base-link"]["kind"], "symlink")
        self.assertEqual(entries["/usr/bin/base-tool"]["kind"], "file")
        with self.assertRaises(BootstrapError):
            build_packages(self.root, plan, output)

    def test_generated_files_and_reviewed_ties(self) -> None:
        write(self.root / "etc/ld.so.cache", b"cache")
        write(self.root / "usr/lib/udev/hwdb.d/20-test.hwdb", b"hwdb")
        (self.lfs / "801-hwdata").write_text(
            "/usr/lib/udev/hwdb.d/20-test.hwdb\t4\troot:root\t644\t\n")
        (self.lfs / "802-systemd").write_text(
            "/usr/lib/udev/hwdb.d/20-test.hwdb\t4\troot:root\t644\t\n")
        (self.lfs / "803-glibc").write_text("/etc/ld.so.cache\t5\troot:root\t644\t\n")
        plan = make_plan(self.root, collect(self.root, lfs_files=self.lfs))
        owners = {package["name"]: {entry["path"] for entry in package["files"]}
                  for package in plan["packages"]}
        self.assertIn("/usr/lib/udev/hwdb.d/20-test.hwdb", owners["hwdata"])
        self.assertNotIn("/usr/lib/udev/hwdb.d/20-test.hwdb", owners["systemd"])
        self.assertNotIn("/etc/ld.so.cache", set().union(*owners.values()))
        self.assertEqual(plan["ownership_conflicts"], [])

    def test_plan_is_json_serialisable(self) -> None:
        write(self.root / "usr/bin/base-tool", mode=0o755)
        (self.lfs / "801-base").write_text("/usr/bin/base-tool\t1\troot:root\t755\t\n")
        plan = make_plan(self.root, collect(self.root, lfs_files=self.lfs))
        self.assertEqual(json.loads(json.dumps(plan))["kind"], "aether-bootstrap-plan")


if __name__ == "__main__":
    unittest.main()
