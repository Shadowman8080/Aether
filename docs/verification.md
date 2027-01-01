# Verification

> Historical 0.3 baseline. See the [0.3.2 development record](modern-desktop-20261006.md)
> for newer features and test results, or return to the [documentation hub](README.md).

This is the honest record of what has actually been tested for Aether 0.3 and
what has not. It is written to be checked against, not to reassure.

**Every result below comes from virtualised or emulated machines. Nothing in
this document certifies physical hardware.**

Test environment: baseline `qemu64` CPU, 6 virtual CPUs, 6 GB RAM, virtual
graphics, VMXNET3 networking, HDA audio. Builds ran on 16 build CPUs.

> `x64` and `x86_64` are the same architecture. Where a document says "x64" it
> means x86-64; there is no separate 32-bit build.

## Completed checks

**Compilation**

- Native Qt, KDE Frameworks, Plasma, desktop applications, printing portal and
  English OCR all compiled successfully.
- Shared-library resolution passed for the desktop shell, both compositors, the
  greeter, search and the core applications.
- GMP, MPFR and MPC were rebuilt for the baseline CPU so they do not emit
  illegal instructions on older processors. Upstream test suites passed,
  including **198 MPFR** and **75 MPC** tests. A `qemu64` CPU probe passed
  calculator and PDF-viewer startup.

**UEFI disk boot (the recommended configuration)**

- Graphical login, rejection of an incorrect password, and **mandatory first-boot
  password change** all passed.
- Plasma Wayland started; DHCP and DNS worked; HTTPS was verified.
- Desktop printing portal initialised; audio output was captured.
- AuraSearch opened on `Super+Space`, computed `2+2=4`, launched Konsole and
  found an indexed local file. Screenshots were reviewed.
- Dolphin, Konsole, Kate, KCalc, Gwenview, Okular and Ark each displayed their
  windows.
- Screen lock and password unlock passed.
- Reboot preserved both the changed password and a test file, and returned to
  the desktop. Shutdown completed normally.

**Other**

- A native Tesseract OCR test recognised a generated English test image.
- System Settings' Quick Settings window and category sidebar were visually
  verified in the final UEFI live ISO after allowing its cold start to finish.
- The final ISO passed a legacy BIOS boot smoke test **to the graphical greeter**
  only; it did not exercise a BIOS live session.
- The released writable `monolithicSparse` VMDK passed `qemu-img compare`
  against the detached release raw image: *Images are identical.*

**Nimbrel (verified on the 0.3 Nimbrel image, this session)**

- `nimbrel-engine.service` and `nimbrel-local.service` both active.
- llama-server served Qwen3.5 0.8B Q4_0 (563,036,064 bytes) on CPU.
- Real completions returned over `/run/nimbrel-engine/engine.sock` at roughly
  6.6 tok/s.
- The desktop client reached the engine end-to-end and produced visible answers.
- Confirmed **no listening TCP port** is opened for AI; the path is Unix
  sockets only.

**Aether Repair and System Restore (verified on the 0.3 live ISO, 2026-12-19; updated 2026-12-31)**

- `python3 src/repair/test_repair.py` runs **46 offline unit tests** and passes.
  They cover baseline validation, tampered-store refusal, the rule fallback
  and AI safety net, dropping issues that have no catalog repair action,
  skipping files a non-root check cannot read, the healthy summary, symlink
  restores, dry-run, cooldown, CLI exit codes, gateway request validation and
  response schema bounds. The later tests cover restore point capture and
  pruning, tampered point refusal, restore-point schema bounds, AI restore
  validation, the restore CLI exit codes, and the desktop window commands,
  menu entry and polkit policy.
- Native chroot planner checks used the bundled engine and local Qwen2.5 0.5B
  Instruct (Q4_K_M) model with real replies. Four synthetic reports (two
  modified files, a failed LightDM unit, a missing config with a broken
  display-manager link, and a mixed report) returned valid constrained JSON
  with `planner: ai`. JSON-schema constrained decoding keeps the model inside
  the catalog actions, reported file ids and allowed units.
- A native chroot restore planner check on 2026-12-31 used the bundled gateway
  and local Qwen2.5 0.5B Instruct (Q4_K_M) model inside the image root. The
  report had one healthy restore point and a modified
  `/etc/xdg/krunnerrc`. The model replied with `restore_point` plus a redundant
  `restore_file`; validation dropped the extra file action.
  `aether-repair restore` recorded `outcome: restored`, `planner: ai`,
  `ai_used: true`, one `restore_point` action, no issues after, and
  `/etc/xdg/krunnerrc` matched the baseline. Its log is
  `/opt/aether/logs/desktop/ai-restore-check-20261231.log`.
- The published release ISO is `aether-0.3-x86_64.iso`,
  2,138,302,464 bytes, SHA-256
  `470bff297eb33348eff7901146b25e6b808b73bd995cafc145ffcd2dadc94b1d`.
  It is under the 2 GiB release file limit with 9,181,184 bytes of margin.
  The 1 January 2027 rebuild replaces the installer, backend and polkit policy
  in `apt-root`, then reassembles the ISO with the image's GRUB modules; its
  El Torito record has BIOS and UEFI boot images, and its squashfs uses `zstd`
  with 1 MiB blocks. The embedded squashfs SHA-256 is
  `be34744fea22d7b0c7693ec78d631586aa2e8d7fc255488fccc787f38d3d2659`.
  Its dpkg database has **459 packages**; the earlier 31 December build of this
  root passed the ownership migration gate with `unowned_critical: []`,
  `blockers: []`, and manifest digest
  `ce0433c94d321116d7515f7aba8f6da78138fe1581097374f70c5d5045831435`.
  `/usr/lib/aether-updates/client.py` matches the source at SHA-256
  `c97a9108f7a2bfdc0d344399af996447613e20c392a14ebc4825a593caf1be33`;
  `/usr/bin/aether-repair` matches the source at SHA-256
  `a938009adf2bc9f5c5cc354937e52bb6cd880b9aff1990ff5c3b3ce578385f57`;
  `/usr/bin/aether-restore-ui` matches the source at SHA-256
  `aa09ef621d490606b55cb96ab05fd64a7fc3d686cdd0eef1ad7900c5aa4e134c`;
  the update trust files, `/usr/share/aether-repair/models/model.gguf`
  (491,400,032 bytes), `/usr/bin/vmtoolsd`, `/usr/lib/libvmtools.so.0` and the
  menu entry are present. The extracted image root passed `dpkg --audit`
  (empty, exit 0), `dpkg-query -W` (459 packages) and `apt-cache stats`
  (`Total package names: 459`). In that extracted root, `aether-update check`
  exited 0 over HTTPS with `state: up-to-date`, `packages: []`, channel
  `development`, `automatic_installation: false` and
  `automatic_restart: false`; the trust is development bootstrap trust only.
- **Installer manual partitioning and reformat warnings (1 January 2027 ISO):**
  `build/desktop/scripts/test-installer-manual.sh` passed against the desktop
  image root (`AETHER_TEST_ROOT=/opt/aether/desktop-system`). In the test a
  kept EFI partition kept its filesystem UUID, an existing root partition was
  reformatted with label `AETHER_ROOT` and PARTUUID
  `4d930fbf-d515-4033-8860-36586b69500b`, a deleted partition was replaced by
  a new swap partition in its space, fstab and signed UEFI files were correct
  (including `sbverify`), and an invalid plan was rejected before the disk
  changed. Pre-flight checks rejected an undersized new EFI partition
  (32 MiB), `/boot` partition (64 MiB), root partition (4 GiB) and ext4 data
  partition (8 MiB), two partitions that used the remaining space, and a kept
  FAT32 partition that was not an EFI system partition; each failed before
  the disk was changed. The automatic UEFI layout passed against an image root
  with refreshed signed Secure Boot files (`INSTALLER_UEFI_PASS`,
  `INSTALLER_BACKEND_PASS`). Manual legacy BIOS plans passed on disposable
  20 GiB disk images with new GPT (BIOS boot, `/boot`, swap, `/`) and new MBR
  (swap, `/`) layouts. The final ISO's extracted squashfs contains installer
  SHA-256
  `38cc5aba227a24d4f1703332dfca4074dbbed98a5de35312b8ae78d1279b0580`,
  backend SHA-256
  `e64fb9e0ad9f6587323b5be50f248f36b1cd8d5c222287eb6ad4485bd99a5046`,
  the updated policy text and signed shim, GRUB and UKI files that pass
  `sbverify` with `db.crt`. VMware Workstation booted the final ISO to the
  live desktop with the **Try Aether** / **Install Aether** dialog. Offscreen
  screenshots of the disk setup, manual partition table and review page with
  the reformat warning were rendered and checked. Not verified on this ISO:
  clicking through the full wizard in the booted VM, booting an installed
  UEFI or BIOS system, partition resizing and installing alongside another
  operating system. The earlier QEMU UEFI and BIOS clean-poweroff tests below
  ran on the 31 December ISO, not on this rebuild.
- **Live UEFI automatic repair test:** a disposable copy of the 19 December
  ISO had a test-only initrd service injected (the release ISO does not contain it).
  The service corrupted `/etc/xdg/kscreenlockerrc` and `/usr/bin/dolphin`
  early in boot, then waited. `aether-repair.timer` started
  `aether-repair.service` automatically. The socket-activated local AI planner
  ran the bundled model. The recorded result was `outcome: repaired`,
  `planner: ai`, `ai.used: true`, with two `restore_file` actions from
  `source: ai`. Both files matched baseline SHA-256, size and mode;
  `aether-repair check --json` exited 0 with `healthy: true`;
  `aether-repair.timer` and `aether-repair-ai.socket` were active and enabled;
  LightDM was active and `plasmashell` was running. Shutdown printed
  `AETHER_LIVE_SHUTDOWN_CLEAN` and `reboot: Power down`. The QEMU run on the
  19 December rebuild took 9 min 57 s (597 s); its log is
  `/opt/aether/build/repair-live-test-uefi-20261219-093638/serial.log`.
- A second live repair selftest on 22 December 2026 used QEMU with KVM
  acceleration and a disposable copy of the 19 December payload and test-only
  initrd service. It passed the same checks; its log is
  `/opt/aether/build/shot-repair-20261222-092642/serial.log`. The gallery
  screenshot comes from that run.
- **22 December 2026 rebuild live check (UEFI, QEMU/KVM):** the unmodified
  rebuilt ISO booted to the live desktop and opened Konsole. `aether-repair
  check` as the live user printed `No problems were found.` After
  `aether-repair.timer` ran automatically, `aether-repair status` printed `No
  problems were found.` and `Result: healthy`. Shutdown printed
  `AETHER_LIVE_SHUTDOWN_CLEAN`. Its log is
  `/opt/aether/build/shot-release-20261222-100034/serial.log`.
- **Live restore test (earlier 31 December 2026 rebuild, UEFI, QEMU/KVM):** a
  disposable copy of that ISO (SHA-256
  `5cd811b9c0ff9549fa501cdfca62b2abbae9f9782a7973a32d0b5b4fcd2fdbab`) had a
  test-only initrd service injected (the release ISO does not contain it). The service ran `aether-repair snapshot
  --offline --json`, which created restore point
  `20261231T091012752511-74cd16b9`. It then corrupted `/etc/xdg/kscreenlockerrc`
  and `/usr/bin/dolphin`. `aether-repair restore --list --json` returned one
  point. The real `aether-repair restore --offline --json` ran as root through
  systemd and the socket-activated local AI service; the restore step took
  69 s. The recorded result was `outcome: restored`, `planner: ai`, model
  `Qwen2.5 0.5B Instruct (Q4_K_M)`, `ai.used: true`, `ai.error: null`,
  `healthy: true`, with one `restore_point` action from `source: ai` that
  restored 44 files from the manual point. Safety point
  `20261231T091120022852-54946900` and after-restore point
  `20261231T091121766537-25128497` were recorded. Both damaged files matched
  baseline size, SHA-256 and mode (644 and 755); `aether-repair check
  --offline --json` exited 0 with `healthy: true`; `last-restore.json`
  recorded `outcome: restored` and `healthy: true`; three points existed;
  `aether-repair.timer`, `aether-repair-ai.socket` and `lightdm.service` were
  active; `plasmashell` ran for the live user; shutdown printed
  `AETHER_LIVE_SHUTDOWN_CLEAN` and `reboot: Power down`. The QEMU run took
  89 s from start to exit. Log:
  `/opt/aether/build/restore-live-test/run-kvm/serial.log`; status:
  `/opt/aether/build/restore-live-test/run-kvm/status`.
- **Aether Restore desktop app live test (earlier 31 December 2026 rebuild,
  UEFI, QEMU/KVM):** the earlier ISO (1,862,735,872 bytes, SHA-256
  `d4b885a5e9081d50200750bf73104cde7caa841d5804206b6b937f86eea77b0e`) includes
  `/usr/bin/aether-restore-ui`, the
  `org.aether.Restore.desktop` menu entry and the `org.aether.repair.manage`
  polkit action. In a disposable copy with a test-only initrd helper (not in
  the ISO), the live desktop opened **Aether Restore** from KRunner. The app
  asked for confirmation and created a manual restore point with 44 files
  (`20261231T095245053037-a384b3a6`, `healthy: true`). The helper then
  corrupted `/etc/xdg/kscreenlockerrc` and `/usr/bin/dolphin`;
  `aether-repair check --offline --json` exited 2. The app's **Restore with
  the local AI planner** action ran `pkexec /usr/bin/aether-repair restore`.
  The result was `outcome: restored`, `planner: ai`, `ai.used: true`. The
  helper verified that both files matched baseline size, SHA-256 and mode and
  that the final offline check exited 0 with `healthy: true`; shutdown printed
  `AETHER_LIVE_SHUTDOWN_CLEAN` and `reboot: Power down`. The QEMU run took
  155 s. Log: `/opt/aether/build/restore-ui-live-test/run-kvm/serial.log`;
  status: `/opt/aether/build/restore-ui-live-test/run-kvm/status`. The
  saved-point menu action was covered by offline tests only.
- **Final update-client rebuild live UEFI test (31 December 2026, QEMU TCG,
  baseline `qemu64`, OVMF):** `test-live-iso.py uefi` (run from a temporary
  copy pointed at `aether-0.3-x86_64.iso`) booted the unmodified final ISO to
  the Plasma desktop and powered off cleanly; the serial log contains
  `AETHER_LIVE_SHUTDOWN_CLEAN` and `reboot: Power down`. Status:
  `/opt/aether/build/live-test-uefi-20261231-064105/status`; log:
  `/opt/aether/logs/desktop/live-test-update-server-final-uefi.log`. The
  earlier rebuilt ISO status
  `/opt/aether/build/live-test-uefi-20261231-025520/status` is historical.
- **Final update-client rebuild live BIOS test (31 December 2026, QEMU TCG,
  baseline `qemu64`, SeaBIOS):** `test-live-iso.py bios` (run from the same
  temporary copy pointed at `aether-0.3-x86_64.iso`) booted the unmodified
  final ISO to the Plasma desktop and powered off cleanly; the serial log
  contains `AETHER_LIVE_SHUTDOWN_CLEAN` and `reboot: Power down`. Status:
  `/opt/aether/build/live-test-bios-20261231-064731/status`; log:
  `/opt/aether/logs/desktop/live-test-update-server-final-bios.log`.
- Screenshots of the live desktop and the repaired status are in the
  [screenshot gallery](screenshots.md).
- **Release ISO live regression:** `test-live-iso.py uefi` and
  `test-live-iso.py bios` both booted the unmodified 19 December ISO to the
  Plasma desktop, opened Konsole and powered off with
  `AETHER_LIVE_SHUTDOWN_CLEAN`. The BIOS run also printed `reboot: Power down`.
  On the 22 December rebuild, `test-live-iso.py uefi` passed the same flow; its
  status is `/opt/aether/build/live-test-uefi-20261222-100940/status`. On the
  31 December rebuild, `test-live-iso.py uefi` passed the same flow under QEMU
  TCG; its status is
  `/opt/aether/build/live-test-uefi-20261231-021000/status`.
- `systemd-analyze verify` passes for the four repair units (the only output
  is from pre-existing CUPS and Avahi legacy socket paths).
- Limits: the repair tests and `test-live-iso.py` runs used QEMU TCG with a
  baseline `qemu64` CPU; the 31 December live restore and desktop-app tests
  used QEMU/KVM. No result is from physical hardware, and no speed claim is
  made for physical machines (the earlier TCG model planner took about four
  minutes). An installed-disk boot of the new ISO was not tested. Repairs and
  restore points on live media affect only the disposable overlay session.
  Restore points cover only the critical file set; they do not remove
  installed applications, change the package database or touch user home
  files. The earlier 31 December rebuilds were not tested for BIOS boot; the
  final update-client rebuild passed both UEFI and BIOS tests, recorded above.

**Aether Server (off-line checks only — nothing built or booted)**

- `build/server/scripts/test-server-roles.py` runs **23 unit tests** and passes.
  They validate the role catalog schema, confirm every role's config templates
  exist, apply roles to a throwaway root and assert the copied configs, service
  enablements, merged firewall ports and audit report, and check the
  directory-join config writers (krb5, sssd, PAM, nsswitch).
- The catalog is parsed and validated inside the chroot by
  `install-server-assets.sh`; a malformed catalog stops the image build.
- **Not verified:** the Qt server installer was never compiled, no role
  software was ever source-built, no server ISO exists, `adcli` is absent so no
  domain join ran, and no installed server has been booted. Every server claim
  beyond the catalog/backend unit tests is unvalidated.

**Secure Boot (QEMU/OVMF, VMware Workstation, VirtualBox)**

- Built and signed shim 15.8, standalone GRUB 2.14 and live/installed UKIs with
  the Aether db key; `sbverify` passed on each.
- Enrolled PK, KEK and db through `efi-updatevar` in Setup Mode.
- Under QEMU/OVMF, the signed live ISO booted with firmware Secure Boot enabled
  to the live LightDM session (`AETHER_LIVE_AUTOLOGIN`,
  `AETHER_LIGHTDM_START`).
- The backend UEFI test reported `INSTALLER_UEFI_PASS`: the ESP contained the
  signed shim, GRUB, installed UKI and chainloader config, all signature-verified.
- An OVMF encrypted-install fixture used the graphical backend on a fresh
  20 GiB disk with LUKS2 and LVM enabled. Firmware verified shim, GRUB and the
  installed UKI; the embedded initramfs unlocked the LUKS volume, activated the
  `aether/root` LV, reported `AETHER_ENCRYPTED_ROOT_MOUNTED` and
  `AETHER_INITRAMFS_SWITCHING_TO_ROOT`, and the installed system reached
  `aether login:` on the serial console. The independent recovery passphrase
  also unlocked the same disk and reached the login prompt. A later rerun used
  cryptsetup 2.8.7 and LVM 2.03.42 compiled from the pinned source archives;
  the boot again reached `aether login:`. That lab runtime is labelled with
  host-library fallbacks, so it is not a production runtime.
- The unencrypted UEFI backend fixture and a four-partition installed-disk boot
  also passed with the same signed UKI and embedded initramfs, reaching
  `aether login:` without a LUKS prompt.
- The repository encrypted fixture (`test-installer-backend.sh` +
  `test-encrypted-boot.py`) installed an encrypted/LVM disk, verified both LUKS
  keyslots, and booted the installed UKI with both the normal and recovery
  passphrases to `aether login:` under OVMF Secure Boot. The source-runtime
  rerun used cryptsetup 2.8.7 and LVM 2.03.42 from the pinned archives.
- The backend-installed disk booted through the signed chain with Secure Boot
  enabled to `aether login:`.
- VMware Workstation 26.0.1, with Secure Boot enabled and the Aether db appended,
  booted both the signed ISO and the installed disk through the signed chain to
  their live/installed LightDM markers and `aether login:`.
- VirtualBox 7.2.22, with EFI Secure Boot enabled and Aether's db enrolled in
  NVRAM, booted both images to the same markers.
- The same final ISO booted under legacy BIOS to the live session as well.

One initial VMware installed-disk run panicked before root mount
(`EXT4-fs (sda3): Could not load journal inode`); its VMDK had been converted
from a truncated intermediate. Rebuilding the VMDK directly and verifying the
root filesystem produced the passing run above. The hypervisor tests enrolled
keys in NVRAM directly; the installer's GUI enrollment action was not run.

This is virtual-machine evidence only. Physical firmware, firmware other than
OVMF/VMware/VirtualBox, and production revocation/rotation remain untested. The
encrypted OVMF rerun used source-built cryptsetup/LVM with labelled host-library
fallbacks; see
[the encrypted OVMF record](verification/20261113/encrypted-ovmf.json). A
disposable OVMF fixture now exercises signed dbx and SBAT revocation with test
keys, but it is not physical or production evidence.

## Repairs that were needed

These are recorded because they explain why naive instructions will not work:

- The session launcher now handles LightDM's command format.
- The CA bundle path is configured so HTTPS verification succeeds.
- Portable math libraries avoid illegal instructions on older CPUs.
- The PAM password-check helper needed correct ownership and permissions for
  screen unlock to work at all.
- Qt was rebuilt with CUPS support and KDE's printing portal was added.
- AuraSearch gained portal application metadata and a cold-start timeout
  suitable for slower machines.
- Drive controllers were moved to SATA and the VM was moved to hardware
  version 17 for VMware Workstation compatibility.

## Not verified

| Area | Status |
|---|---|
| **Physical hardware** | Not tested at all. Every result is virtualised/emulated. |
| **ARM64 / i686 / Raspberry Pi** | Not built, not updated, not tested. |
| **BIOS unlock automation** | Intermittent — **not** marked as passing. |
| **VMware clipboard / drag-drop** | Only partially verified. |
| **VirtualBox integration** | Boot and Secure Boot validated; clipboard/shared-folder integration outstanding. |
| **Suspend / resume** | Hibernation disabled pending an encrypted-resume design. |
| **HDR / VRR** | Not tested. |
| **Accessibility workflows** | Not tested end to end. |
| **Removable / encrypted media** | Removable media not tested. Encrypted installed root has OVMF lab evidence only. |
| **Plug-and-play devices** | udev device policy, the Aether Devices manager, hotplug notifications, `lspci`/`lsusb` and the extra kernel driver classes are implemented in source but **not compiled or boot-tested**; no physical-hardware claim. |
| **Multi-user lock boundaries** | Not tested. |
| **Aether Server edition** | Catalog/backend unit tests only. No compile, ISO, role software, adcli or booted server. |

## BIOS unlock — the specific known-flaky test

The first BIOS run completed application tests but rejected the scripted unlock
password. A private input probe in a disposable VM found three shifted
characters were incorrect despite the correct input length. The harness now
sends modifier press/release events separately and clears the field explicitly.
The probe was removed and the original PAM configuration restored before normal
password-unlock verification.

One normal-PAM BIOS unlock cycle then passed, but its repeated cycle failed, so
**BIOS unlock automation is not marked as fully passing.** The UEFI disk and
final UEFI ISO full-session passes remain the release evidence.

Earlier failed logs are retained. No diagnostic PAM module and no captured
token are present on the release disk. The disposable overlay's test password
was reset after the focused check; the release disk was unchanged.

## Interpretations and limits

- A successful `qemu-img compare` proves the shipped disk matches the built
  image. It proves nothing about hardware compatibility.
- Compilation success and emulated-VM success do **not** establish that every
  hardware platform works.
- The live ISO has no graphical installer and does not retain changes after
  shutdown.
- The security work is an incomplete implementation of a 192-item checklist. It
  is not a security certification and no compliance claim is made.

## Release artefact checksums

From the 0.3 Nimbrel release:

| Artefact | SHA-256 |
|---|---|
| Nimbrel ISO | `5d4fb3456592048ad4ebbe0c045f902ca9c850dec2eae8a2bd234dc66baf4d1b` |
| Nimbrel VMDK | `1c8185e0882de36993d14ff9e6775086142c68678fee0486900ffc3c04c9eb61` |

## Still outstanding

Release signing ownership and trust enrollment; Secure Boot key custody,
production rotation and revocation; TPM enrollment and attestation; an authenticated production repository with
maintained automatic security updates; firmware/microcode update coverage; broad
MAC and application sandbox coverage; a maintained browser; Flatpak permission
UI; tested multi-user lock/suspend/accessibility boundaries; FIDO, central
identity and biometrics; USB/Thunderbolt enrollment; network-profile and VPN
policies; audited update rollback; protected remote logs; independent immutable
backups; and an independent security assessment.