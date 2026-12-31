# The apt chain and the synthetic package database

The Aether base image is Linux From Scratch / BLFS built by **jhalfs**. It ships
with no package database at all: no `var/lib/dpkg/status`, no
`var/lib/pacman/local`, no `var/lib/rpm/Packages`. This directory records how a
real package manager was added on top of that source-built base, and how the
ownership database those tools need was synthesised from the build metadata
that survived.

Nothing here is a route to upgrading the base. See
[`../../docs/licensing.md`](../../docs/licensing.md) for the licensing review and
[`../AETHER-UPDATE-POLICY.md`](../AETHER-UPDATE-POLICY.md) for what updates are
allowed to do.

## What was built

Everything below was compiled **inside a chroot of the extracted desktop
rootfs** (glibc 2.44, libstdc++ 6.0.36, GCC 16.2.0, CMake 4.4.2), not on the
guest and not by attaching a binary distribution's repositories. No Arch or
Ubuntu package source is used; every component is upstream source built for
`-march=x86-64 -mtune=generic`, matching the rest of the image.

The base chain — xxHash through apt — is scripted in
[`chain/build-chain.sh`](chain/build-chain.sh), driven by
[`chain/sources.lock`](chain/sources.lock). The script downloads each pinned
archive, verifies its SHA-256, applies the two source fixes, and installs the
six components in order. The store components after apt are documented in
[`chain/README.md`](chain/README.md).

Build order (each step depends on the previous):

| # | Component | Version | Role |
|---|---|---|---|
| 1 | xxHash | 0.8.2 | apt dependency (`find_package(XXHASH)`) |
| 2 | Berkeley DB | 5.3.28 | apt dependency (`find_package(Berkeley)`); only the library and headers |
| 3 | triehash | 0.3 | apt build-time tool (`find_program`, fatal if absent) |
| 4 | libmd | 1.1.0 | provides the top-level `md5.h` dpkg needs |
| 5 | **dpkg** | 1.23.11 | package installer and ownership database |
| 6 | **apt** | 3.3.3 | package manager / `apt-get`, `apt-cache`, `apt-ftparchive` |
| 7 | libyaml | 0.2.5 | libxmlb / AppStream dependency |
| 8 | libxmlb | 0.3.29 | AppStream dependency |
| 9 | jansson | 2.15.1 | PackageKit dependency |
| 10 | **AppStream** | 1.0.5 | metadata; built with `-Dqt=true` for `AppStreamQt` (Qt 6) |
| 11 | **PackageKit** | 1.4.0 | package abstraction daemon, apt backend |
| 12 | **PackageKit-Qt** | 1.1.4 | Qt 6 bindings used by Plasma Discover |
| 13 | **plasma-discover** | 6.7.4 | the software store itself |

Notes that cost real time and should not be rediscovered:

- **xxHash** is built with its own Makefile (`make PREFIX=/usr` and
  `make install PREFIX=/usr`). That installs the header apt probes for, not
  only the shared library.
- **Berkeley DB needs `CC="gcc -fpermissive"`.** GCC 16 rejects the K&R probe
  functions' implicit `int`; without the flag every POSIX mutex probe fails and
  configure aborts with `Support for FCNTL mutexes was removed in BDB 4.8`.
  The proven options are `--enable-shared --disable-static --disable-cxx
  --disable-tcl --disable-debug --disable-compat185`.
- **dpkg needs a one-line source fix.** `lib/dpkg/log.c` calls `free()` without
  including `<stdlib.h>`; GCC 16 treats the implicit declaration as an error.
  `build-chain.sh` inserts the include before `<dpkg/fdio.h>` and refuses to
  continue if the patch did not apply. dpkg is configured with `--with-libmd`,
  `--disable-dselect`, `--without-libselinux` and `--disable-nls`.
- **libmd, not libbsd.** dpkg's `md5.h` lookup fails with the libbsd layout;
  libmd installs a top-level `include/md5.h`, which is what the build wants.
- **The Berkeley DB command-line utilities were removed.** apt uses only
  `libdb`; shipping `db_*` tools would claim files with no purpose.
- **`liblfs`, `libfuse3`, `libpcre2`, `libseccomp` and `libselinux` are not apt
  dependencies here.** `FindLFS.cmake` tests `sizeof(off_t) >= 8` natively,
  which is already true on x86_64, so the LFS shim is never required.
- **`aptdaemon` was dropped.** PackageKit 1.4.0's apt backend links
  `dependency('apt-pkg', '>=1.9.2')` directly. The working chain is
  **dpkg → apt → PackageKit (apt backend) → plasma-discover**; there is no
  aptdaemon in it.
- **apt CMake options:** `-DUSE_NLS=OFF -DWITH_DOC=OFF -DWITH_TESTS=OFF
  -DWITH_HEGEL_TESTS=OFF -DREQUIRE_MERGED_USR=ON -DCMAKE_BUILD_TYPE=Release`.
  Always pass `-DCMAKE_INSTALL_LIBDIR=lib`: CMake otherwise chooses `lib64`
  and puts `libapt-pkg` and `apt-pkg.pc` where this image's loader and
  pkg-config do not look. `build-chain.sh` deletes its apt build directory
  before configuring so a stale `lib64` cache cannot survive.
- **PackageKit meson options:** apt backend only; systemd, elogind,
  offline_update, legacy_tools, introspection, bash_completion,
  gstreamer_plugin, gtk_module, cron, python_backend, man_pages and gtk_doc all
  off.
- **plasma-discover** has only `WITH_KCM` and `WITH_NOTIFIER` options (both
  default on); its backends are selected by dependency detection. Two fixes
  were required:
  1. add `#include <QQmlEngine>` to `kcm/updates.cpp`;
  2. configure with `-DCOMPILER_HAS_HIDDEN_VISIBILITY=TRUE
     -DCOMPILER_HAS_HIDDEN_INLINE_VISIBILITY=TRUE`. Without this, CMake's
     `GenerateExportHeader` produced empty export macros under ECM's
     `-fvisibility=hidden`, so the plugins linked against an empty
     `libDiscoverCommon`.
- **AppStream** was rebuilt with `-Dqt=true` (`qt-versions` defaults to `['6']`)
  to produce `libAppStreamQt`.

## The synthetic ownership database

`gen-dpkg-db.py` writes a synthetic `/var/lib/dpkg/status` and
`/var/lib/dpkg/info/*.{list,md5sums}` describing the files already present. It
takes per-file ownership from the build metadata that survived:

- `native-build-metadata/jhalfs/installed-files/` — exact LFS chapter-8 lists;
- `var/lib/jhalfs/BLFS/instpkg.xml` — LFS+BLFS names and versions;
- `native-desktop/logs/*.log` — installed paths parsed from CMake
  `-- Installing:`, meson `Installing X to DIR`, autotools/libtool install
  commands, symlink blocks and Boost.Build `common.copy`;
- explicit pattern sets for the apt-chain packages this work added.

Result on the legacy 0.3 desktop rootfs: **422 packages**, **404,049 ownership
records**, **374,499 md5sum entries**, covering **158,025 of 177,515** real
files. `dpkg -l`, `dpkg --audit` and `dpkg -V` are clean, `dpkg -S` resolves
paths, and `apt-cache stats` reads all 422 as normal packages. The unowned
remainder is man/doc/perl/python/grub files whose packages left no file list.
That database is historical. The current 0.3.3 `apt-root` has **459 packages** (456 base components plus
`aether-updates 0.3.3-2aether1`, `aether-repair 1.0-1aether1` and
`aether-vmware-desktop 13.1.0-1aether1`; `aether-runtime` is upgraded to
`1.0-2aether1`) installed from real per-component `.deb` payloads, not from
this synthetic writer; ownership manifest
`/home/don/aether-recover/ownership-manifest-iso.json`, digest
`ce0433c94d321116d7515f7aba8f6da78138fe1581097374f70c5d5045831435`. See
[the package-manager documentation](../../docs/package-manager.md).

The legacy database is explicitly synthetic: `Section: aether-synthetic`, a
generated `Maintainer`, and one package per built component. It exists so the
tools can *reason about* the system, not so `apt upgrade` can replace
source-built packages with unverified binaries.

## Shared ownership rules

`package-rules.json` is the single reviewed source for file ownership rules. It
is used by both `gen-dpkg-db.py` (the legacy synthetic database) and
`src/updates/bootstrap_packages.py` (real payload derivation), so the two cannot
drift apart. It records:

- `patterns` — per-component install globs, including components whose install
  logs did not survive;
- `overrides` / `override_prefixes` — ties resolved by review, such as
  `hwdb.d` belonging to `hwdata` rather than every package that installs a
  matching file;
- `generated` — files produced on the target (`ld.so.cache`, the `ldconfig`
  cache, `info/dir`, `grub.cfg`, `grubenv`) that no package may claim.

`gen-dpkg-db.py` reads it from its own directory, or from `AETHER_PACKAGE_RULES`.
Editing ownership rules inside either script instead of this file is not
supported.

### Authoritative migration

`src/updates/package_migration.py` is the replacement path. It reads real
`.deb` payloads, creates a complete ownership and dependency manifest, audits
an offline root, and applies a backed-up metadata migration only if every
critical file is covered and every dependency resolves. `bootstrap_packages.py`
derives real payloads from the shipped root and the surviving install records;
the current 0.3.3 root has **457 packages**, `dpkg --audit` is clean, and
`package_migration.py check` passes with manifest digest
`ee7d896a2967e346812bb47880a86f999d2f31486844c4bc17293313fc3a2dbe`
(`/home/don/aether-recover/ownership-manifest-updates.json`). The currently
published 0.3.3 ISO predates this root and does not include the updater or the
new package; a new image must be built from the updated root. The old synthetic
database is historical; it is not an update source.

Both image builders require `AETHER_OWNERSHIP_MANIFEST` and run
`package_migration.py check` before repacking. This is a deliberate hard stop:
a clean `dpkg --audit` on a synthetic database is not evidence that an update
is safe.

The migration deliberately does not execute maintainer scripts during metadata
conversion. Package scripts are installed for later dpkg operations, but the
migration itself only adopts files whose digests already match the manifest.

## Verification

`proof-chain.sh` runs inside the chroot and proves the chain end to end:

1. builds real `.deb` packages with `dpkg-deb`;
2. `dpkg -i`, `dpkg -s`, `dpkg -L`, runs the installed binary;
3. `dpkg -V` detects an intentionally modified file (`??5?????? /usr/bin/...`);
4. `dpkg` refuses to overwrite a file owned by another package;
5. `dpkg -r` removes cleanly;
6. a local `file:` apt repository is indexed with `apt-ftparchive`, and
   `apt-get update` / `install` (selecting the newest of two versions) /
   `remove` all work;
7. the transient repository and test packages are removed again.

All checks pass. See `logs/apt/` on the build host for the captured transcripts.

## Running it: what is checked, and what is not

The chain is **built and shipped in `aether-0.3-x86_64.iso`**. That is a
build-time claim. This section is the runtime one, and it is deliberately blunt
about the difference.

`aether-apt-check` (installed at `/usr/bin/aether-apt-check`) is the runtime
check, and the boot self-test (`S99aether`) runs it on every
`aether.selftest=1` boot. It verifies that:

- `dpkg`, `apt-get` and `apt-cache` **execute**, not merely exist. This is the
  check that matters: with a wrongly regenerated loader cache `apt-get` is
  present and still dies on `libapt-private.so.0.0`.
- `/var/lib/dpkg/status` is present and reports installed packages, so dpkg and
  apt are reasoning about a populated system.
- `dpkg --audit` is clean. `--audit` exits 0 even when it reports damage, so its
  output is what gets checked.
- the PackageKit pieces Discover needs are in place: the unit, the D-Bus
  activation file, `libpk_backend_apt.so`, and `plasma-discover`.
- **no package repository is attached.** This is asserted, not assumed. Aether
  attaches no Arch or Ubuntu repository by policy, so a source appearing in
  `sources.list` or `sources.list.d` fails the check.

Exit status is `0` healthy, `1` present but broken, `2` no chain on this profile.
The self-test reports `1` as FAIL and `2` as an explicit SKIP, so an absent
chain can never be mistaken for a passing one.

Its test suite runs offline against a throwaway tree and needs no dpkg:

```
sh build/scripts/test-apt-check.sh
PASS=20 FAIL=0
```

Cases include the broken-loader-cache failure, an empty dpkg database, audit
damage, a repository attached in either `sources.list` or `sources.list.d`, and
a comment-only file correctly *not* counting as a repository.

### Honest gaps

- **The live ISO has been booted.** The 29 November 2026 build booted to the
  live desktop under QEMU/KVM, and `apt-get`, `dpkg`, `apt-cache`,
  `packagekitd` and `plasma-discover` were executed there. `aether-apt-check`
  itself has not yet been run inside that booted session. The ARM64 console
  image has no package chain and will report SKIP, which is correct.
- **No repository exists**, so `apt-get install` cannot fetch anything. The
  chain can install a local `.deb` and nothing more. Aether's own signed
  repository is still unimplemented; see [`../src/updates`](../../src/updates).
- **The Discover UI was never clicked through**, so "the store works" is not
  claimed. PackageKit is D-Bus activated and is deliberately *not*
  `systemctl enable`d.
- `build-unified-iso.sh` now fails the build if `apt-get` will not execute or
  dpkg reports no packages, instead of printing the result and continuing.

## Reproducing

The base chain is reproducible with the committed script. Run it inside the
extracted-root chroot, with this repository's `build/apt/chain/` directory
available there:

```sh
# inside the target chroot, as root
AETHER_CHAIN_ROOT=/build/chain \
AETHER_CHAIN_JOBS="$(nproc)" \
  bash build/apt/chain/build-chain.sh
```

The script downloads all six archives from
[`chain/sources.lock`](chain/sources.lock), checks every SHA-256 before
extracting, applies the BDB `-fpermissive` flag and the dpkg `<stdlib.h>`
patch, configures apt with `-DCMAKE_INSTALL_LIBDIR=lib`, and logs each step to
`$AETHER_CHAIN_ROOT/logs/`. `--fetch-only` performs just the download and
digest check. The remaining store components are documented in
[`chain/README.md`](chain/README.md).

`gen-dpkg-db.py` and `proof-chain.sh` remain useful for the legacy synthetic
database and the isolated dpkg/apt proof. `docs/licensing.md` documents the
GPL-2+ / GPL-2.0-only boundary that made dpkg and apt usable alongside
Aether's `GPL-3.0-or-later` code.

## Shipping it

The chain reaches a bootable image through the scripts in [`iso/`](iso/): one
rebuilds the desktop ISO from this chroot, one merges the chain into the
AI image to make the single x86_64 `aether-0.3-x86_64-unified.iso`, and two
prove it (serial boot to login, and a baseline-CPU probe). See
[`iso/README.md`](iso/README.md) for the sizes, digests, the union method and
the image-`ldconfig` trap that silently breaks `apt-get`.
