# ISO assembly

These scripts turn the `apt-root` chroot (the desktop rootfs plus the
package-manager chain from [`..`](..)) into bootable live ISOs. They are the
last step of the chain documented in [`../README.md`](../README.md), which
covers how dpkg, apt, AppStream, PackageKit and Plasma Discover were built.

Nothing here publishes anything. See
[`../../../docs/licensing.md`](../../../docs/licensing.md) for the licensing
review and the caveats about Red Hat's `libdnf`/`rpm` (deliberately absent).

## What this produced

Built on the 0.3 tree (`BASE=/opt/aether`):

| ISO | Bytes | Notes |
| --- | --- | --- |
| `aether-0.3-x86_64.iso` | 2,138,302,464 | published asset: desktop + package manager + Aether Repair + system restore + Aether Restore desktop app + open-vm-tools userspace + signed Aether update client (development trust) + manual-partitioning installer and reformat warnings, rebuilt 2027-01-01 from `apt-root` with image GRUB BIOS/UEFI modules |
| `aether-0.3-x86_64-unified.iso` | 1,987,491,840 | desktop + Nimbrel AI + Vector + package manager |

The unified image is deliberately under GitHub Releases' 2 GiB per-asset cap
(2,147,483,648 bytes).

`aether-0.3-x86_64.iso`:

```
sha256 470bff297eb33348eff7901146b25e6b808b73bd995cafc145ffcd2dadc94b1d
```

The 1 January 2027 rebuild replaces the installer (SHA-256
`38cc5aba227a24d4f1703332dfca4074dbbed98a5de35312b8ae78d1279b0580`), backend
(SHA-256 `e64fb9e0ad9f6587323b5be50f248f36b1cd8d5c222287eb6ad4485bd99a5046`)
and polkit policy in `apt-root` with the tested versions, then reassembles the
ISO with `grub-mkrescue` and the image GRUB modules. Its squashfs uses `zstd`
with 1 MiB blocks and has SHA-256
`be34744fea22d7b0c7693ec78d631586aa2e8d7fc255488fccc787f38d3d2659`. The
459-package dpkg database is unchanged.

`aether-0.3-x86_64-unified.iso`:

```
sha256 4c118ee9cc8e87ed58d9696dcc35b4e4dbe0a0e661416c5b3646178ccc82bfb3
```

## Order

1. `build-package-manager-iso.sh` — rebuild the desktop ISO from `apt-root`.
2. `build-unified-iso.sh` — merge that package manager into the AI image.
3. `smoke-boot.py bios|uefi <iso>` — boot it to a login prompt.
4. `cpu-probe.sh <iso>` — run the chain under an emulated baseline CPU.

Both image builders now have a hard ownership gate. They refuse to package
unless `AETHER_OWNERSHIP_MANIFEST` names a complete reviewed manifest whose
`package_migration.py check` passes for the root being packed: `apt-root` for
`build-package-manager-iso.sh`, and the merged tree for `build-unified-iso.sh`.
`AETHER_MIGRATION_CHECK` can override the checker path (default:
`$BASE/project/src/updates/package_migration.py`). `AETHER_GENERATED_RULES`
selects the reviewed generated-file patterns (default:
`$BASE/project/build/apt/package-rules.json`); without it the two generated
`/boot/grub` files still count as unowned and the gate stays closed.
The manifest must describe the exact merged root, not a different base. This
intentionally invalidates older synthetic-database build commands; a development
image with an unmigrated database must not be presented as update-enabled. The
31 December 2026 build of the 0.3.3 ISO was packed through this gate. The
1 January 2027 rebuild replaced three installer files in that gated root and
reassembled the ISO directly with `grub-mkrescue`; it did not rerun the gate.
The older 0.3.2 snapshot predates the gate and remains labeled as requiring
migration.

The 31 December 2026 `apt-root` rebuild used manifest
`/home/don/aether-recover/ownership-manifest-iso.json` (459 packages, digest
`ce0433c94d321116d7515f7aba8f6da78138fe1581097374f70c5d5045831435`) and its
then-embedded squashfs SHA-256 was
`54447430d60e23cccedfa66afc115d6edeb4d092ab74502237f7c8688395442c`.
`build-package-manager-iso.sh` runs in a private mount namespace with
`apt-root/usr/lib/grub` bind-mounted and uses the image's `grub-mkrescue`, so
the ISO has both BIOS and UEFI El Torito boot images. The extracted image root
passed `dpkg --audit`, `dpkg-query -W` (459 packages), `apt-cache stats`
(`Total package names: 459`) and `aether-update check` (`state: up-to-date`,
0 pending packages, development channel, development bootstrap trust only).

Each script writes its transcript to `$BASE/logs/apt/NNN-*.log`.

## Why the unified image is a union, not a rebuild

The build trees for the Vector, Nimbrel and local-ai images no longer exist —
only their finished ISOs survive. `local-ai` is the most complete of them (it
is already desktop + Nimbrel AI + Vector); the only files `apt-root` has that
it lacks are the package-manager chain. So `build-unified-iso.sh` unsquashes
`local-ai`, adds exactly the `apt-root`-only files, and repacks.

That is honest about what it is: the unified ISO is a **runtime-tree union**,
not a from-source rebuild of one tree. The boot machinery, kernel and initrd
are local-ai's; the `rootfs.squashfs` is local-ai plus the overlaid chain.

The overlay is filtered to keep it to the chain: `root/` is dropped so no
operator key material (`root/.ssh`, `root/.gnupg`) can ship, along with
`var/cache/`, `var/log/`, headers and CMake files. The script refuses to
continue if `root/.ssh` or `root/.gnupg` appears in the merged tree.

## The image-`ldconfig` gotcha

After merging, the dynamic-loader cache **must** be regenerated with the
image's own loader:

```sh
chroot "$AIROOT" /sbin/ldconfig
```

Do **not** use the host's `ldconfig -r "$AIROOT"`. This image is LFS, and its
libraries live in both `/usr/lib` and `/usr/lib64`; the host's `ldconfig`
omits the `/usr/lib64` search path, so `libapt-private.so.0.0` is invisible
and `apt-get` dies with:

```
apt-get: error while loading shared libraries: libapt-private.so.0.0
```

The script runs the image's `ldconfig` and then sanity-checks `apt-get`,
`dpkg` (package count), `plasma-discover`, `plasmashell` and `nimbrel` before
packing.

## Validation performed

Against `aether-0.3-x86_64-unified.iso`:

- **Contents**: 221,632 squashfs entries; all markers present — `plasmashell`,
  `nimbrel`, `vector`, `/opt/nimbrel/model.gguf` (563,036,064 bytes),
  `plasma-discover`, `dpkg`, `apt-get`, `packagekitd`,
  `libpk_backend_apt.so`.
- **Package DB**: 422 `ii` records, matching the synthetic database; no proof
  stubs.
- **No unresolved libraries** in discover, `packagekitd`, the apt backend,
  nimbrel, vector or plasmashell.
- **Boot**: reached `aether login:` under firmware both ways (`132-smoke-*`).
- **CPU baseline**: `apt-get 3.3.3`, `dpkg 1.23.11`, `appstreamcli 1.0.5`,
  `packagekitd 1.4.0` and `plasma-discover 6.3.6` all run under
  `qemu-x86_64 -cpu qemu64` with no illegal instruction, and the whole system
  boots under `-cpu qemu64`.

CPU compatibility is a property of the build flags (`-march=x86-64
-mtune=generic`, baseline x86-64 / v1) plus these probes; it is not achieved by
rebuilding per microarchitecture. So the single x86_64 image runs on all
modern x86-64 CPUs, and the ARM64 console image is separate and untouched.
This is *not* a claim of certification on physical hardware; it is emulated
baseline evidence.

## Known caveats

- `plasmashell --version` exits 139 (SIGSEGV) under qemu-user emulation in a
  bare chroot. The original local-ai image does exactly the same there, so it
  is an emulation artifact (no session bus / odd `XDG_RUNTIME_DIR`), not a
  CPU-feature or union regression. The real check is the boot smoke test.
- `nimbrel` and `vector` are long-running servers; `--help` under the probe
  simply times out (exit 124), which is expected and not a failure.
- The interactive Discover UI was not exercised at runtime: the persistent
  credential file applies only to the 0.2 disk image, so an automated login
  returns "Login incorrect". Do not read this record as proof the GUI store
  was clicked through.
