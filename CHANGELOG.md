# Change log

This file records changes in Aether for each published release and image rebuild.
It also records source changes that are not yet in a published image. Items
marked "source only" are not in any published image.

Newest changes come first. Release assets and old notes are on the
[releases page](https://github.com/Shadowman8080/Aether/releases). More detail
for the current image is in the [0.3.3 release record](docs/release-20261129.md)
and the [verification record](docs/verification.md).

## 2027-01-01 — Rebuild of `0.3.3-dev.20261129` with manual partitioning and reformat warnings (published)

This rebuild replaces the earlier 31 December ISO on the existing
`0.3.3-dev.20261129` release. It includes the live-ISO fixes below.

Published assets:

- `aether-0.3-x86_64.iso` — 2,138,302,464 bytes, SHA-256
  `470bff297eb33348eff7901146b25e6b808b73bd995cafc145ffcd2dadc94b1d`
  (9,181,184 bytes under the 2 GiB release file limit)
- `SHA256SUMS` — 88 bytes, checksum for the ISO

Changed:

- **Disk setup like Ubuntu's installer.** The disk page now offers **Erase disk
  and install Aether** and **Manual partitioning**. Manual partitioning shows
  the selected disk's partition table and lets the user create a new GPT or MBR
  partition table, add, edit and delete partitions, choose the filesystem
  (Ext4, Ext3, Ext2, Swap, FAT32 for the EFI system partition, or a 1 MiB BIOS
  boot partition) and mount point (`/`, `/boot`, `/boot/efi`), keep an existing
  EFI partition without formatting, and format existing or new partitions in
  free space. `src/desktop/installer/main.cpp` and
  `build/desktop/installer/main.cpp` are identical copies.
- **Reformat warnings.** The review page shows an orange warning that lists
  each disk or partition that will be formatted or deleted. The final
  confirmation dialog, shown after the exact `ERASE /dev/...` text is entered,
  warns that the disk is about to be reformatted and that the data cannot be
  recovered. New partition table and partition delete dialogs also warn before
  they change the plan, and the progress page and backend messages state that
  data on the formatted partitions is erased.
- **Installer backend.** `aether-installer-backend` accepts `mode: manual` with
  the partition plan and applies it only after all validation succeeds. It
  preserves kept partitions, sets the `AETHER_ROOT` label used by the signed
  UKI and the fixed root PARTUUID, writes fstab entries for the chosen root,
  `/boot`, `/boot/efi` and swap partitions, and keeps the automatic layout when
  no manual plan is given. The automatic path now defines `AETHER_EFI_LABEL`
  (the source previously raised `NameError` at the FAT formatting step). The
  root copy now excludes the `/boot/efi` directory, so a live image whose
  `/boot/efi` is owned by another uid no longer fails with `tar: Cannot change
  ownership` on the FAT EFI partition. Tool lookup also searches `/usr/sbin`
  and the other standard tool directories when `pkexec` supplies a minimal
  `PATH`. The legacy BIOS path installs GRUB for `i386-pc` with the discovered
  absolute tool path, runs `/usr/sbin/grub-mkconfig` inside the new system, and
  adds the serial console only when GRUB finds a serial port; it points to the
  kernel relative to a separate `/boot` partition when one exists.
- **Signed Secure Boot assets in the ISO.** The local image roots carried older
  `usr/share/aether/secureboot` files whose shim failed signature verification
  and whose UKI still used a fixed root PARTUUID. The rebuilt ISO uses the
  current signed assets from `build/desktop/assets/usr/share/aether/secureboot`;
  the UKI boots the root by `LABEL=AETHER_ROOT` and finds an encrypted root by
  `LABEL=AETHER_CRYPT`.
- **Pre-flight size and EFI checks.** Before any disk change, the backend and
  the GUI reject a root partition smaller than 12 GiB, a `/boot` partition
  smaller than 256 MiB, a new or reformatted EFI system partition smaller than
  64 MiB, a formatted ext2/ext3/ext4 partition smaller than 16 MiB, and more
  than one partition that uses the remaining space. A kept `/boot/efi`
  partition must be a FAT32 EFI system partition; a FAT32 data partition that
  is not an EFI system partition must be formatted before it can be used as
  `/boot/efi`. The GUI reserves the 1 MiB BIOS boot partition that the backend
  adds automatically for a new GPT table on legacy BIOS. The review page and
  final confirmation dialog now state that a new partition table erases the
  whole disk.
- **Disk page edits survive Back.** Returning to the disk page no longer reloads
  the disk list and discards a manual partition plan; the Refresh button reloads
  the disks.
- **Published release records.** `docs/release.json`, `docs/index.html`,
  `docs/release-20261129.md`, `docs/verification.md`, `README.md`,
  `docs/getting-started.md` and `build/apt/iso/README.md` now record this
  rebuild. The GitHub release title, notes and assets were updated with the new
  ISO size, hash and test results.

Verified on 2027-01-01 with the locally rebuilt ISO (2,138,302,464 bytes,
SHA-256 `470bff297eb33348eff7901146b25e6b808b73bd995cafc145ffcd2dadc94b1d`):

- `build/desktop/scripts/test-installer-manual.sh` passed against the desktop
  image root (`AETHER_TEST_ROOT=/opt/aether/desktop-system`): a kept EFI
  partition kept its filesystem UUID, an existing root partition was
  reformatted with label `AETHER_ROOT` and PARTUUID
  `4d930fbf-d515-4033-8860-36586b69500b`, a deleted partition was replaced by a
  new swap partition in its space, fstab and signed UEFI files were correct
  (including `sbverify`), and an invalid plan was rejected before the disk
  changed.
- Pre-flight checks rejected an undersized new EFI partition (32 MiB), `/boot`
  partition (64 MiB), root partition (4 GiB) and ext4 data partition (8 MiB),
  two partitions that used the remaining space, and a kept FAT32 partition that
  was not an EFI system partition. Each plan failed before the disk was changed.
- The `apt-root` source of the squashfs passed `dpkg --audit` (empty, exit 0)
  and `dpkg-query -W` lists 459 packages. The squashfs uses `zstd` with 1 MiB
  blocks and its SHA-256 matches the embedded copy in the ISO.
- `build/desktop/scripts/test-installer-backend.sh` with
  `AETHER_TEST_UEFI=1` passed the automatic layout against an image root after
  the signed Secure Boot files were refreshed (`INSTALLER_UEFI_PASS`,
  `INSTALLER_BACKEND_PASS`).
- Manual legacy BIOS plans passed on disposable 20 GiB disk images: a new GPT
  layout with BIOS boot, `/boot`, swap and `/` (GRUB `i386-pc` installed, GRUB
  config, kernel, modules, fstab and boot sector checked) and a new MBR layout
  with swap and `/`.
- The ISO squashfs (SHA-256
  `be34744fea22d7b0c7693ec78d631586aa2e8d7fc255488fccc787f38d3d2659`)
  contains the rebuilt installer (SHA-256
  `38cc5aba227a24d4f1703332dfca4074dbbed98a5de35312b8ae78d1279b0580`), the
  backend (SHA-256
  `e64fb9e0ad9f6587323b5be50f248f36b1cd8d5c222287eb6ad4485bd99a5046`), the
  updated policy text and signed shim, GRUB and UKI files that pass `sbverify`
  with `db.crt`. The live GRUB configuration has the conditional serial console.
- VMware Workstation booted the new ISO to the Aether live desktop with the
  **Try Aether** / **Install Aether** dialog (checked in a window screenshot).
- The installer built with CMake/Ninja in the desktop build root. Offscreen
  screenshots of the disk setup page, manual partition table, review page with
  the reformat warning and manual review page were rendered and checked.

Not verified on this ISO: clicking through the installer in the booted VM (the
host provides no guest input for the wizard), booting an installed UEFI or BIOS
system from the new ISO, partition resizing, and installing alongside another
operating system.

## 2027-01-01 — Live-ISO fixes: no-serial boot and VMware display autofit (published in the 1 January rebuild)

These changes are in the source tree and in the 1 January 2027 rebuild.

Fixed:

- **Live ISO boot on machines without a serial port.** The live GRUB
  configuration now adds `console=ttyS0` only when GRUB finds a serial port.
  Before, `console=ttyS0` came last on a machine with no serial port, so
  `/dev/console` pointed at a missing device, LightDM's pre-start write failed,
  and the live media stopped at a text login.
  `build/desktop/scripts/build-desktop-iso.sh` and
  `build/apt/iso/build-package-manager-iso.sh` write the conditional
  configuration.
- **VMware display autofit.** KScreen's KDED daemon re-applied its stored
  1280x800 mode 2-10 seconds after open-vm-tools set the resolution to fit the
  VMware window. `build/desktop/scripts/configure-vmware-desktop.py` now writes
  `/etc/xdg/kded5rc` with `[Module-kscreen] autoload=false`, and the image root
  used for the local rebuild has the same file. The KScreen backend service
  and display tools are unchanged, but the daemon that restores saved display
  layouts on X11 no longer auto-starts. Wayland sessions are not affected
  because KWin manages outputs there.

Verified in VMware Workstation on 2027-01-01 with the locally rebuilt ISO
(2,123,368,448 bytes, SHA-256
`419f22584281e7057c48af8a59d6d7abd8db71ef09a313c192866caebcf7d75f`):

- The live desktop booted without a serial port. The host log showed VMware
  Tools version 13344 type 4, `toolbox-dnd` 13.1.0.0.25218885 and
  `guestInfo.detailed.data`.
- VMware sent `Resolution_Set 1718 920`; the guest changed from 1280x800 to
  1718x920 once and stayed there. The Aether desktop filled the VM window.
- On a diagnostic boot of the same image content (before the KScreen setting),
  `aether-vmware-tools` reported all components present, `vmtoolsd.service`
  and `vmware-vmblock.service` active, and the X11 user daemon running.

Not verified on this ISO: dragging the VMware window to a new size, clipboard
and drag-and-drop, display-setting tools, and installed-system behavior.

## 2026-12-31 — Rebuild of `0.3.3-dev.20261129` with signed update client and merged package root (published)

This rebuild replaces the earlier 31 December ISO on the existing
`0.3.3-dev.20261129` release.

Published assets:

- `aether-0.3-x86_64.iso` — 1,886,269,440 bytes, SHA-256
  `36192ee76154cf01258e9500de8d1c8b909b2be11dd1fd279ea5dfaadceb8c8e`
- `SHA256SUMS` — checksums for the ISO

Added:

- **Signed Aether update client** (`aether-updates 0.3.3-2aether1`) with pinned
  development TUF and OpenPGP trust for `https://updates.aetherlinux.org/aether`
  (channel `development`). The trust is development bootstrap trust only;
  production release keys are not created. The client checks automatically,
  asks before installing, uses a separate system copy with a trial boot, and
  never restarts automatically. The one-day timestamp is refreshed manually;
  no scheduler is installed.
- Merged the current desktop root into `apt-root` as real `.deb` packages:
  `aether-runtime 1.0-2aether1` (updated installer, VMware tools and live/secure
  boot files), `aether-repair 1.0-1aether1` (Aether Repair, System Restore,
  Aether Restore desktop app and local model) and
  `aether-vmware-desktop 13.1.0-1aether1` (open-vm-tools userspace and required
  runtime libraries). The dpkg database now has **459 packages** and passes the
  ownership gate with manifest digest
  `ce0433c94d321116d7515f7aba8f6da78138fe1581097374f70c5d5045831435`.
- `build/apt/iso/build-package-manager-iso.sh` now uses the image's GRUB
  modules in a private mount namespace and the image's `grub-mkrescue`, so the
  rebuilt ISO has both BIOS and UEFI El Torito boot images. The squashfs uses
  `xz` with the x86 BCJ filter and 1 MiB blocks.

Changed:

- The published ISO is 1,886,269,440 bytes — 261,214,208 bytes under the 2 GiB
  release file limit. Its embedded squashfs SHA-256 is
  `54447430d60e23cccedfa66afc115d6edeb4d092ab74502237f7c8688395442c`.
- `docs/release.json`, `README.md`, `docs/index.html`,
  `docs/release-20261129.md`, `docs/package-manager.md`, `docs/verification.md`,
  `docs/architecture.md`, `docs/README.md`, `build/apt/iso/README.md`,
  `build/AETHER-UPDATE-POLICY.md`, `build/apt/README.md`,
  `build/desktop/updates/README.md`, `src/updates/README.md` and `SECURITY.md`
  now record the 459-package root, build changes and development update trust.
  The GitHub release notes and title were updated with the new asset size and
  hash.

Verified on the rebuilt ISO:

- Ownership gate: `ready: true`, `blockers: []`, `unowned_critical: []`,
  manifest digest `ce0433c94d321116d7515f7aba8f6da78138fe1581097374f70c5d5045831435`.
- Extracted image root: squashfs digest matched the stage build; `dpkg --audit`
  empty (exit 0); `dpkg-query -W` and `apt-cache stats` show 459 packages;
  key update, Repair/Restore and open-vm-tools files are present; source hashes
  match for `/usr/lib/aether-updates/client.py`, `/usr/bin/aether-repair` and
  `/usr/bin/aether-restore-ui`.
- `aether-update check` in the extracted image root exited 0 over HTTPS:
  `state: up-to-date`, `packages: []`, channel `development`,
  `automatic_installation: false`, `automatic_restart: false`.
- Live UEFI desktop test (`test-live-iso.py uefi`, QEMU TCG, OVMF) passed on the
  unmodified final ISO: boot to the Plasma desktop and clean poweroff
  (`AETHER_LIVE_SHUTDOWN_CLEAN`, `reboot: Power down`); status
  `/opt/aether/build/live-test-uefi-20261231-064105/status`.
- Live BIOS desktop test (`test-live-iso.py bios`, QEMU TCG, SeaBIOS) passed on
  the unmodified final ISO: boot to the Plasma desktop and clean poweroff
  (`AETHER_LIVE_SHUTDOWN_CLEAN`, `reboot: Power down`); status
  `/opt/aether/build/live-test-bios-20261231-064731/status`.

## 2026-12-31 — Rebuild of `0.3.3-dev.20261129` with Aether Restore desktop app (published)

This rebuild replaces the earlier 31 December ISO on the existing
`0.3.3-dev.20261129` release.

Published assets:

- `aether-0.3-x86_64.iso` — 1,862,735,872 bytes, SHA-256
  `d4b885a5e9081d50200750bf73104cde7caa841d5804206b6b937f86eea77b0e`
- `SHA256SUMS` — checksums for the ISO

Added:

- **Aether Restore**, a simple desktop window (`aether-restore-ui`) and
  application menu entry (`org.aether.Restore.desktop`). It calls the existing
  `aether-repair snapshot`, `aether-repair restore`, and `aether-repair restore
  --point ID` commands through `pkexec`. The local AI planner and all checks
  stay in `aether-repair`. The window asks for confirmation before each change,
  shows the command output, and does not use a shell.
- Added polkit action `org.aether.repair.manage` for `/usr/bin/aether-repair`
  (active local session) and installed the app, menu entry and policy in
  `build/desktop/scripts/configure-repair.py`. (`4e06cb0`)
- Added five UI tests; the repair suite now has 46 offline tests. Updated
  `README.md`, `docs/repair.md` and `src/repair/README.md`. (`4e06cb0`)

Changed:

- The published ISO is 1,862,735,872 bytes. That is 284,747,776 bytes under the
  2 GiB release file limit. Its embedded squashfs SHA-256 is
  `55c6c777294ddf6e8e266e878b46dd5753713a6e6455f28c06a41e76082651a2`.
- `/usr/bin/aether-restore-ui` in the ISO matches the source at SHA-256
  `aa09ef621d490606b55cb96ab05fd64a7fc3d686cdd0eef1ad7900c5aa4e134c`.
  The menu entry and polkit policy also match the repository.
  `/usr/bin/aether-repair` is unchanged at SHA-256
  `a938009adf2bc9f5c5cc354937e52bb6cd880b9aff1990ff5c3b3ce578385f57`.

Verified on the rebuilt ISO:

- **Live desktop test (UEFI, QEMU/KVM):** on a disposable copy of the new ISO
  with a test-only initrd helper, the app was opened from KRunner on the live
  desktop. It created a manual restore point with 44 files. The helper then
  corrupted `/etc/xdg/kscreenlockerrc` and `/usr/bin/dolphin`. The app ran
  **Restore with the local AI planner** through `pkexec`; the result was
  `outcome: restored`, `planner: ai`, `ai_used: true`. Both files matched the
  baseline, the final check was healthy, and shutdown was clean. The test took
  155 s. Log: `/opt/aether/build/restore-ui-live-test/run-kvm/serial.log`.
  The test helper is not in the ISO.
- `build/desktop/scripts/test-live-iso.py uefi` passed on the unmodified new
  ISO: boot to the desktop and clean power off. Status:
  `/opt/aether/build/live-test-uefi-20261231-025520/status`.
- The earlier 31 December CLI restore, chroot planner and automatic repair
  checks still apply because `/usr/bin/aether-repair` is unchanged in this
  rebuild.
- Not tested on this rebuild: BIOS boot and physical hardware. The live test
  used the local AI planner; the saved-point menu action has offline test
  coverage only.

Documentation:

- Updated the ISO hash in `README.md`, the release record, `docs/release.json`,
  `docs/index.html`, `build/apt/iso/README.md` and the verification record;
  updated the GitHub release notes and linked the desktop app documentation.

## 2026-12-31 — Rebuild of `0.3.3-dev.20261129` (published at the time)

This rebuild replaces the 22 December ISO on the existing
`0.3.3-dev.20261129` release. It was replaced later on 31 December 2026 by the
rebuild with the **Aether Restore** desktop app.

Published assets:

- `aether-0.3-x86_64.iso` — 1,862,735,872 bytes, SHA-256
  `5cd811b9c0ff9549fa501cdfca62b2abbae9f9782a7973a32d0b5b4fcd2fdbab`
- `SHA256SUMS` — checksums for the ISO

Added:

- **Aether System Restore** in Aether Repair. `aether-repair snapshot` saves a
  restore point of the critical files; `aether-repair restore` asks the local
  Qwen2.5 0.5B model to choose a verified restore point, with a rule-based
  fallback to the newest healthy point. `aether-repair restore --point ID`
  restores one named point without the model. Automatic points are written
  around repairs and restores and when the healthy critical-file fingerprint
  changes; the newest 5 automatic points are kept and manual points stay.
  Every point is verified against its manifest and every source digest before
  any file changes; points do not remove applications, change the package
  database or touch home files. (`2e5099d`)
- Restore point documentation in `docs/repair.md`, `src/repair/README.md`, the
  build mirror and the docs hub. (`2e5099d`)
- Added eight repair tests for restore points, validation and the restore CLI;
  the repair suite now has 41 tests.

Changed:

- The published ISO is 1,862,735,872 bytes. That is 284,747,776 bytes under the
  2 GiB release file limit. Its embedded squashfs SHA-256 is
  `13b7bae30b7617b1c7875c19fb2c3d4024a95e80048ad33b44e7d48483cb9a82`.
- `/usr/bin/aether-repair` in the ISO matches the source at SHA-256
  `a938009adf2bc9f5c5cc354937e52bb6cd880b9aff1990ff5c3b3ce578385f57`.

Verified on the rebuilt ISO:

- Native chroot planner check with the bundled gateway and local Qwen2.5 0.5B
  Instruct (Q4_K_M) model: with one healthy restore point and a modified
  `/etc/xdg/krunnerrc`, the model replied with `restore_point` plus a redundant
  `restore_file`. Validation kept the restore point, `aether-repair restore`
  recorded `outcome: restored`, `planner: ai`, `ai_used: true`, no issues
  after, and the file matched baseline. Log:
  `/opt/aether/logs/desktop/ai-restore-check-20261231.log`.
- **Live UEFI restore test (QEMU/KVM):** a disposable copy with a test-only
  initrd service created a manual restore point, corrupted
  `/etc/xdg/kscreenlockerrc` and `/usr/bin/dolphin`, then ran
  `aether-repair restore --offline --json`. The local model chose
  `restore_point`; the recorded result was `outcome: restored`, `planner: ai`,
  `ai.used: true`; one `restore_point` action from `source: ai` restored 44
  files. Safety and after-restore points were recorded, both files matched
  baseline size, SHA-256 and mode, the final offline check was healthy,
  `aether-repair.timer`, `aether-repair-ai.socket` and LightDM were active,
  Plasma started, and shutdown printed `AETHER_LIVE_SHUTDOWN_CLEAN`. The
  restore step took 69 s and the QEMU run 89 s. The test service is not in the
  release ISO. Log: `/opt/aether/build/restore-live-test/run-kvm/serial.log`.
- `build/desktop/scripts/test-live-iso.py uefi` passed on the unmodified ISO:
  boot to the desktop and clean power off. Status:
  `/opt/aether/build/live-test-uefi-20261231-021000/status`.
- Not tested on this rebuild: BIOS boot and physical hardware.

Documentation:

- Updated the ISO size and hash in `README.md`, the release record,
  `docs/release.json`, `docs/index.html`, `build/apt/iso/README.md` and the
  verification record; added system restore to the website recovery feature
  text and the GitHub release notes.

## 2026-12-22 — Rebuild of `0.3.3-dev.20261129` (published)

This rebuild replaces the 16 December ISO on the existing
`0.3.3-dev.20261129` release.

Published assets:

- `aether-0.3-x86_64.iso` — 1,862,727,680 bytes, SHA-256
  `27de5d18cb43835ced1feb5d2f3beb2a8daad68333eae743360cc75ce8996818`
- `SHA256SUMS` — checksums for the ISO

Added:

- **Aether Repair**, automatic repair of critical desktop files, services and
  boot files. `aether-repair.timer` runs `aether-repair auto` 3 minutes after
  boot and every 12 hours. A local Qwen2.5 0.5B Instruct model (Q4_K_M, run by
  llama.cpp) chooses a repair from a fixed catalog through a root-only socket.
  A rule-based safety net applies repairs the model misses. The model gets no
  shell, no network socket and no access to user files.
- Repair documentation (`docs/repair.md`), two live screenshots
  (`37-live-desktop-rebuilt.png`, `38-repair-status.png`) and links in the
  README, documentation hub and website. (`94a322d`)

Changed:

- The ISO build script uses the `grub-mkrescue` boot path with one default
  entry and direct kernel and initramfs paths for BIOS and UEFI. It writes
  squashfs with `xz` BCJ for x86 and 1 MiB blocks. (`60260f0`)
- The published ISO is 1,862,727,680 bytes. That is 284,755,968 bytes under the
  2 GiB release file limit. Its embedded squashfs SHA-256 is
  `da878dbfac0d04a97609e22b8730bbec3db6d2be3a2d00ec55e9ae69fa8b3990`.

Fixed:

- `aether-repair check` no longer reports root-only files as missing or
  modified when a non-root user runs it. It skips paths it cannot read.
- Healthy runs now record the summary `No problems were found.` The result is
  set before the summary on healthy, no-actions and planned paths.
- Added three repair tests; the repair suite now has 33 tests. (`1563686`)

Verified on the rebuilt ISO:

- Under QEMU/KVM and UEFI, the unmodified ISO booted to the live desktop and
  opened Konsole. `aether-repair check` as the live user printed
  `No problems were found.` After the automatic timer,
  `aether-repair status` printed `No problems were found.` and
  `Result: healthy`. Shutdown was clean.
- `build/desktop/scripts/test-live-iso.py uefi` passed: boot to the desktop,
  open Konsole, clean power off.
- `/usr/bin/aether-repair` in the ISO matches the fixed source at SHA-256
  `0f7497eafeccd0e1ad0ce9c3d421c07650cb91b20e555293875eb9752049364c`.
- Not tested on this rebuild: BIOS boot and physical hardware.

Documentation:

- Updated the ISO size and hash in `README.md`, the release record,
  `docs/release.json`, `docs/index.html`, `docs/getting-started.md`,
  `build/apt/iso/README.md` and `media/README.md`. Updated the GitHub release
  notes. (`66445b9`)

## 2026-12-19 — Local rebuild (not published)

These changes entered the published release through the 22 December rebuild.

- Added Aether Repair source, services, fixed file catalog, model pin, AI
  gateway, build scripts, notices and tests. (`289001a`)
- Changed the ISO build script to the `grub-mkrescue` boot path and `xz` BCJ
  with 1 MiB squashfs blocks. (`60260f0`)
- Checked the unmodified ISO under UEFI and BIOS. In a disposable copy with a
  test-only initrd service, the automatic timer restored two corrupted files
  (`/etc/xdg/kscreenlockerrc` and `/usr/bin/dolphin`) with the AI planner
  (`outcome: repaired`, `planner: ai`). The test service is not in the release
  ISO.

## 2026-12-17 — Live ISO test harness

- `build/desktop/scripts/test-live-iso.py` now waits for the Plasma desktop to
  render, opens Konsole, requests power off from the session and checks the
  clean shutdown marker. This is a test harness change; it is not in the image.
  (`4a8defb`)

## 2026-12-16 — Rebuild of `0.3.3-dev.20261129` (published at the time)

- Added source-built open-vm-tools 13.1.0-25218885 userspace to the x86_64
  desktop image, with a resolution plugin patch for the Xorg modesetting
  driver. VMware can set the guest resolution to match the VM window. Added
  the `aether-vmware-tools` component, build script and patches. (`4322b69`)
- Kept the installer fit fixes and the **Try or Install Aether** icon from the
  11 and 12 December changes.
- Verified in VMware Workstation: the live X11 desktop started at 1280x800, and
  the host command `MKS SetGuestResolution` changed it to 1000x650, 1152x864,
  1440x900, 1024x768 and back to 1280x800. The desktop reflowed at each size.
  An earlier ISO without open-vm-tools stayed at 1280x800. The test used the
  host command, not a drag of the VM window.
- Updated docs and download metadata. The ISO from this rebuild (SHA-256
  `d783360d9c3e17431f7fa14473d4ea97ab541a8c80d00733b1a2a7402e64fbc7`) was
  replaced on 22 December.

## 2026-12-12 — Rebuild of `0.3.3-dev.20261129` (published at the time)

- The installer window keeps clear of the desktop dock and the window frame,
  and each page scrolls, so its buttons stay visible on small displays and in
  VMware. (`02547d8`)
- Updated docs and website metadata for the rebuilt ISO. (`4a92d02`)

## 2026-12-11 — Installer and live desktop (in the 12 December rebuild)

- The installer sets its window to the available screen area, leaves room for
  the window frame and the bottom dock, and scrolls each page. (`5dae52a`)
- The live desktop shows a **Try or Install Aether** icon. (`5dae52a`)

## 2026-11-29 — Release `0.3.3-dev.20261129` (source-built package manager)

- dpkg 1.23.11, apt 3.3.3, PackageKit 1.4.0 with the apt backend,
  PackageKit-Qt 1.1.4 and plasma-discover 6.7.4 are built from pinned upstream
  sources and installed in the image, with AppStream 1.0.5, libxmlb 0.3.29,
  libyaml 0.2.5, jansson 2.15.1, libmd 1.1.0, Berkeley DB 5.3.28 and xxHash
  0.8.2. (`c72ebb1`)
- The dpkg database holds 456 packages written by dpkg. The ownership migration
  gate passes with `unowned_critical: []` and manifest digest
  `c41de58252476cca7e34bb32d88c66b1666548eab24cc84f6fd8f0686b17ace4`.
- Added `build/apt/chain/build-chain.sh` and `sources.lock` for a reproducible
  chain build with pinned SHA-256 values. (`7e01e09`)
- Verified in the live image: apt-get 3.3.3, dpkg 1.23.11, `dpkg --audit`
  clean, `apt-get check` exit 0, `apt-cache stats` 456 package names,
  packagekitd 1.4.0 and Discover 6.7.4.
- Limits: no package repository is attached, the chain packages have no
  `Depends` metadata, and Discover was not exercised against a remote catalog.
- Added `docs/release-20261129.md`, `docs/package-manager.md` and chain build
  notes; updated the README, documentation hub, website, release metadata and
  getting-started guide. (`fec4ae9`)

## 2026-11-16 — Release `0.3.2-dev.20261116` (refreshed desktop image)

- Republished the 12 November x86_64 desktop image under a new tag with the ISO,
  VM bundle, checksums, release notes and verification file.
- Verified: the live unified kernel image passes `sbverify`; BIOS boot reaches
  the welcome dialog; the UEFI installer backend completes a fresh install and
  reports `INSTALLER_UEFI_PASS` and `INSTALLER_BACKEND_PASS`; the converted VMDK
  matches the raw disk with `qemu-img compare`.
- Limits: UEFI graphical output is not confirmed, so the VM is BIOS-only; no
  physical hardware; no public update feed.
- Source only: added fail-closed package ownership bootstrap and migration
  tools, the shared ownership rules file and the package ownership gate. The
  reconstructed desktop root has 444 dpkg-recorded packages and passes the
  gate. (`e697d7c`)
- Updated the download page. (`6c91ea5`)

## 2026-11-15 — Download site, documentation and Secure Boot assets

- Added the static Aether download site under `docs/` for GitHub Pages.
  (`cba148a`)
- Added feature screenshots and a generated release metadata manifest; improved
  page navigation and accessibility. (`de2fcda`, `b98d789`)
- Added signed Secure Boot install assets and a curated documentation gallery.
  (`52cacdf`)
- Published the November development snapshot docs and kept the install and
  VirtualBox guidance BIOS-first. (`bee1fd2`, `920d2f8`)

## 2026-10-11 — Plug-and-play device support (source only)

- Added Aether Devices source and build files: udev rules, device manager,
  hotplug notifications, rescan helper and a kernel config delta. Not compiled
  into an image or boot-tested. (`776385a`)

## 2026-10-10 — Server edition and fixes (source only)

- Added the Aether Server edition in source: role catalog, graphical installer,
  install backend and first-boot service. Unit-tested; not compiled or booted.
  (`6558974`)
- Fixed the Aether-root check, offline service enabling and the ISO release
  marker in the server files. (`c1e6bf4`)

## 2026-10-06 and 2026-10-07 — Release `0.3.2-dev.20261006` and following work

Release `0.3.2-dev.20261006` (tagged 6 October, published 7 October 2026):

- Added the Aether Glass sound theme and its reversible user installer.
  (`96a1650`)
- Unified the desktop images with desktop sounds, icon motion and guest
  integration, replacing the separate desktop, security, Vector and local-AI
  variants. (`abc746b`)
- Added modern desktop controls and gated signed updates. (`70132fe`)
- Fixed the recovery dependency and the baseline CPU inference build, and added
  image fault tests. (`068b23c`)
- Completed recovery validation and the modern desktop snapshot record.
  (`f7f7e83`)
- The earlier 0.3.1 unified draft was superseded before publication; it is not
  an available release.

Next-release work after the tag (source and candidate work; not part of the
`0.3.2-dev.20261006` release):

- Added the documented acceptance criteria and source regression CI. (`bde7d9f`)
- Audited critical runtime ownership. (`67a400d`)
- Added connection trust policies and native boot security prerequisites.
  (`ce5fcf9`)
- Added recovery controls and verified network trust transitions. (`8006db3`)
- Built a native security candidate and verified signed boot rejection.
  (`1993635`)
- Kept first-boot services opt-in and Nimbrel on demand. (`e575314`)
- Recorded candidate boot, security and inference checks. (`879b82f`)
- Added opt-in USB protection with automatic rollback. (`3570cff`)
- Verified encrypted backup restoration and adjusted the corruption test.
  (`c88ef92`, `9fb47bf`)
- Recorded passing BIOS and UEFI integrated candidate checks. (`01ec7f8`)
- Compiled Settings and the installer in GitHub CI. (`75a09b8`)

## 2026-10-04 — apt/dpkg integration and login fixes

- Replaced the pacman leftovers with dpkg and apt in the live update tooling.
  (`925a554`)
- Added `aether-apt-check` to the boot self-test: a missing chain is a SKIP and
  a broken chain is a FAIL. (`c664c90`)
- Added opt-in automatic login and Active Directory sign-in. (`f656042`)
- `aether-login ad join` now reports the missing `adcli` tool instead of
  failing silently. (`a583cf3`)

## 2026-10-02 — Package chain, ISO assembly, VMware input and TUF bootstrap

- Documented the apt/dpkg chain, added the synthetic dpkg database tooling and
  proof script, and documented dpkg/apt licensing. (`780052d`, `8976b27`,
  `3bc8c1a`)
- Added x86_64 ISO assembly scripts, a serial boot smoke test and the qemu64
  baseline CPU probe; BIOS and UEFI reached `aether login:`. (`ac21728`)
- Enabled in-kernel vmmouse and added the `aether-vmware-tools` helper.
  (`4e7ea1e`)
- Added the TUF root bootstrap ceremony and recorded Linux validation.
  (`e34ffe2`)

## 2026-10-01 — Release `0.3.0` (Aether 0.3 development snapshot)

- Published the first public source snapshot: on-device Nimbrel (Qwen3.5 0.8B
  via llama.cpp over Unix sockets), Vector, AuraSearch, KDE Plasma 6 desktop,
  custom greeter, installer, restic backups and GnuPG/TUF update tooling, with
  a full screenshot and video gallery. (`9016476`, `5613e9e`)
- Added the `build/` tree with build recipes, kernel and Buildroot
  configurations, overlays, security tooling and patches, plus the 0.3 desktop
  build records. (`93bcfb2`, `a745d30`, `1b0197d`)
- Published the `0.3.0` release assets, including the unified ISO, the
  historical ARM64 console prototype ISO, the Corresponding Source archive and
  the upstream source parts, and pointed the README at them. (`9697836`)
- Merged the repository-creation stub and kept the GPL-3.0-or-later LICENSE.
  (`4ca7de7`)

## 2026-09-30 — Initial commits

- Initial commit and initial public Aether 0.3 development snapshot.
  (`9016476`, `e69ded6`)
