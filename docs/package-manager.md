# The package manager in Aether 0.3.3

Aether now ships a **real package manager**: `dpkg`, `apt`, PackageKit and
Plasma Discover are compiled from pinned upstream sources and installed into the
same `apt-root` that becomes the live image. The 456-package database is
written by dpkg itself, not by a script that imitates one.

> **Update (31 December 2026):** the current `apt-root` has **459 packages**
> (the 456 base packages plus `aether-updates 0.3.3-2aether1`,
> `aether-repair 1.0-1aether1` and `aether-vmware-desktop 13.1.0-1aether1`;
> `aether-runtime` is upgraded to `1.0-2aether1`). Its ownership gate passes
> with manifest digest
> `ce0433c94d321116d7515f7aba8f6da78138fe1581097374f70c5d5045831435`, and it
> verifies the signed development repository at
> `https://updates.aetherlinux.org/aether` with development bootstrap trust
> only. The published `0.3.3-dev.20261129` ISO (rebuilt 1 January 2027 from the
> 31 December 2026 root) is built from this root and includes the updater and
> the rebuilt installer. See
> [`build/AETHER-UPDATE-POLICY.md`](../build/AETHER-UPDATE-POLICY.md) and
> [`build/desktop/updates/README.md`](../build/desktop/updates/README.md). The
> verification section below records the earlier 456-package base check.

This page records what was built, how, what was verified, and what remains
unfinished. It is deliberately narrower than the rest of Aether's documentation:
it describes the package-manager chain only.

## What is in the image

| Component | Version | Built from |
|---|---|---|
| xxHash | 0.8.2 | upstream release |
| Berkeley DB | 5.3.28 | Oracle release |
| triehash | 0.3 | upstream (build-time only, not shipped) |
| libmd | 1.1.0 | upstream release |
| **dpkg** | **1.23.11** | Debian source release |
| **apt** | **3.3.3** | Debian source release |
| libyaml | 0.2.5 | upstream release |
| libxmlb | 0.3.29 | upstream release |
| jansson | 2.15.1 | upstream release |
| AppStream | 1.0.5 | upstream release, `-Dqt=true` |
| **PackageKit** | **1.4.0** | upstream release, apt backend |
| PackageKit-Qt | 1.1.4 | upstream release, Qt 6 |
| **plasma-discover** | **6.7.4** | upstream release |

The chain is built inside a chroot of the image root with its own toolchain
(GCC 16.2, CMake 4.4.2, Meson 1.12, Qt 6.11.2, KF6 6.29). No Arch, Ubuntu or
other binary distribution package is unpacked into Aether, and no package
repository is attached.

## What was verified

Run in the final `apt-root` and in the booted live image:

```text
$ dpkg --version
Debian 'dpkg' package management program version 1.23.11 (amd64).

$ apt-get --version
apt 3.3.3 (amd64)

$ dpkg --audit
(no output, exit 0)

$ dpkg-query -f '${Package}\n' -W | wc -l
459

$ apt-get check
Reading package lists...
Building dependency tree...
(exit 0)

$ apt-cache stats
Total package names: 459

$ /usr/libexec/packagekitd --version
Version 1.4.0

$ /usr/bin/plasma-discover --version
discover 6.7.4
```

`apt-get`, `dpkg`, `packagekitd`, `plasma-discover` and
`libpk_backend_apt.so` are all present in the built ISO's squashfs, and the
squashfs's `/var/lib/dpkg/status` contains 459 package records. The image was
built by `build/apt/iso/build-package-manager-iso.sh` after
`package_migration.py check` passed with `unowned_critical: []`.

## Patches and build notes that cost time

These are the deviations from a plain `./configure && make`; each is required
on this toolchain.

- **Berkeley DB 5.3.28**: configure probes use K&R `main()`. GCC 16 makes
  implicit `int` an error, every POSIX mutex probe fails, and configure aborts
  with `Support for FCNTL mutexes was removed in BDB 4.8`. Build with
  `CC="gcc -fpermissive"`; configure then reports
  `POSIX/pthreads/library/x86_64/gcc-assembly`.
- **dpkg 1.23.11**: `lib/dpkg/log.c` calls `free()` without `<stdlib.h>`. GCC 16
  treats the implicit declaration as an error. Add the include.
- **apt 3.3.3**: CMake chooses `lib64` on this image unless told otherwise; pass
  `-DCMAKE_INSTALL_LIBDIR=lib` so `libapt-pkg`, `libapt-private` and
  `apt-pkg.pc` live where the rest of the image and pkg-config expect them.
- **AppStream 1.0.5**: the build runs a freshly built `appstreamcli` before its
  library is installed; compile with
  `LD_LIBRARY_PATH=<build>/src:<build>/qt`.
- **triehash** is a Perl script (`triehash.pl`), installed as `triehash` for
  apt's build only and not included in the image.
- **apt configuration**: the package ships an empty, comment-only
  `/etc/apt/sources.list` and empty `sources.list.d/` and `preferences.d/`
  directories. This removes the startup warnings and makes the no-repository
  policy explicit; `aether-apt-check` still fails if a repository is added.

## Ownership and updates

The chain is installed as twelve real `.deb` packages
(`xxhash`, `bdb`, `libmd`, `libyaml`, `libxmlb`, `jansson`, `appstream`,
`dpkg`, `apt`, `packagekit`, `packagekitqt`, `plasma-discover`) built from the
files the builds installed. dpkg recorded them, so every chain file has an
owner and the migration gate passes.

That is a statement about **ownership**, not about **updates**. Aether attaches
no Arch or Ubuntu binary distribution repository. Signed Aether package updates
are checked through the separate TUF repository described in
[`build/AETHER-UPDATE-POLICY.md`](../build/AETHER-UPDATE-POLICY.md) with
explicit install approval and a trial boot; automatic installation and restart
remain disabled. The package manager still exists so the system can reason about
its own files and install local `.deb` files it has verified.

## Known limits

- The twelve chain packages have **no `Depends` metadata** yet. `apt-get check`
  is clean because nothing declares dependencies; a future packaging pass should
  add them.
- The live session can install a local `.deb`, but there is no repository, so
  `apt-get install <name>` cannot fetch anything.
- `packagekitd` is D-Bus activated and is not enabled as a service. The Discover
  window was built and launches, but the store was not exercised against a
  remote catalog.
- No maintainer scripts are shipped in the chain packages.
- The 456 base packages cover the source-built desktop; the current 459-package
  image database adds the updater, repair/restore and VMware desktop packages.
  It is not yet the complete universe of every file in the image.

## Reproducing

The base six components are automated by
[`build/apt/chain/build-chain.sh`](../build/apt/chain/build-chain.sh), driven by
[`sources.lock`](../build/apt/chain/sources.lock). Run it as root inside the
scratch chroot:

```sh
AETHER_CHAIN_ROOT=/build/chain AETHER_CHAIN_JOBS="$(nproc)" \
  bash build/apt/chain/build-chain.sh
```

It verifies every pinned SHA-256, applies the BDB `-fpermissive` flag and the
dpkg `<stdlib.h>` patch, and configures apt with
`-DCMAKE_INSTALL_LIBDIR=lib`. `--fetch-only` stops after verification.

The chain was built in a scratch copy of `apt-root`, then the resulting files
were packaged and installed into the real root:

1. copy `apt-root` to a scratch chroot and mount `/proc` and `/dev`;
2. run `build-chain.sh` to build xxHash, BDB, triehash, libmd, dpkg and apt;
3. build libyaml, libxmlb, jansson, AppStream, PackageKit, PackageKit-Qt and
   Discover;
4. package the new files per component and install them with
   `dpkg --root`;
5. rebuild `/home/don/aether-recover/ownership-manifest.json` and run
   `package_migration.py check --generated build/apt/package-rules.json`;
6. run `build/apt/iso/build-package-manager-iso.sh` with
   `AETHER_OWNERSHIP_MANIFEST`, `AETHER_MIGRATION_CHECK` and
   `AETHER_GENERATED_RULES` set.

The source archives and their SHA-256 digests are recorded in
`build/apt/chain/sources.lock`; the exact steps are in
`build/apt/chain/README.md`.
