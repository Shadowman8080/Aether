# Aether Linux

**A Linux distribution built from source. Work in progress — not release-ready.**

[Website](https://shadowman8080.github.io/Aether/) · [Documentation](docs/README.md) · [Change log](CHANGELOG.md) · [Development downloads](https://github.com/Shadowman8080/Aether/releases) · [October 6 progress](docs/modern-desktop-20261006.md) · [Image verification](docs/modern-desktop-20261006.md#validation)

**New in the 1 January package-manager snapshot:** Aether now has a real
package manager, a signed update client and Ubuntu-style manual disk
partitioning with clear reformat warnings. `dpkg` 1.23.11, `apt` 3.3.3,
PackageKit 1.4.0 and Plasma Discover 6.7.4 are compiled from pinned upstream
sources and installed into the image; dpkg itself owns the **459-package**
database. `apt-get`, `dpkg`, `apt-cache`, `packagekitd` and `plasma-discover`
all run in the live session. The release ISO is `aether-0.3-x86_64.iso`,
SHA-256
`470bff297eb33348eff7901146b25e6b808b73bd995cafc145ffcd2dadc94b1d`
([release notes](docs/release-20261129.md)). This rebuild adds manual
partitioning (keep, delete, format and create partitions, with new GPT or MBR
tables), pre-flight size and EFI checks, and reformat warnings on the review
page and in the final confirmation dialog. The **signed Aether update client**
with pinned development trust for `https://updates.aetherlinux.org/aether`
(development bootstrap trust only; production keys are not configured),
**Aether System Restore**, the **Aether Restore** desktop app, Aether Repair,
source-built open-vm-tools userspace, the screen-sized installer, the **Try or
Install Aether** desktop icon, the conditional serial console and the VMware
display autofit fix remain in the image. It keeps the `grub-mkrescue`
BIOS/UEFI boot path, `zstd` compression with 1 MiB blocks, and the non-root
`aether-repair check` fix.

**Aether Repair** checks critical desktop files, services and boot files. The
local Qwen2.5 0.5B model picks a repair or restore point from a fixed catalog
on a root-only socket, and a rule-based safety net applies any repair the model
misses ([automatic repair and system restore](docs/repair.md),
[verification](docs/verification.md)).

**Still true from earlier snapshots:** Beam and Pilot are implemented and
unit-tested in source, but no published image contains them; production OS update
trust remains unconfigured (the image carries development bootstrap trust for the
development update feed), and Aether is a work in progress.

Aether is a from-scratch desktop Linux built by compiling every package in its
base system from pinned upstream sources. No binary distribution is downloaded
and repackaged. No prebuilt distro is bootstrapped.

Right now it boots, logs in, and runs a real desktop with a local AI assistant
that answers questions with nothing leaving the machine. It is also honest about
everything that is not finished yet — see [Status](#status) and
[What is not done](#what-is-not-done).

<p align="center">
  <img src="media/screenshots/34-live-desktop.png" width="880" alt="The Aether 0.3 live desktop booted from the new ISO">
  <br><sub>The live desktop from the rebuilt ISO: no installer dialog, no mockup.</sub>
</p>

---

## Package management, for real

<p align="center">
  <video src="media/videos/04-package-manager.mp4" width="880" controls muted loop playsinline></video>
  <br><sub>04 — <code>apt-get --version</code>, <code>dpkg --audit</code>,
  <code>apt-cache stats</code>, <code>packagekitd</code> and Discover in the live
  ISO. 17 s.</sub>
</p>

`dpkg`, `apt`, PackageKit and Plasma Discover are built from pinned upstream
sources — not unpacked from another distribution — and installed in the same
root that becomes the live image. The package database is written by dpkg, so
every file in the chain has an owner and the migration gate passes with
`unowned_critical: []`.

<p align="center">
  <img src="media/screenshots/35-apt-get-version.png" width="880" alt="apt-get 3.3.3 and its supported modules in the live ISO">
</p>
<p align="center">
  <img src="media/screenshots/36-package-manager-chain.png" width="880" alt="apt-cache stats showing 456 packages, packagekitd 1.4.0 and Discover 6.7.4">
</p>

What the live image actually reports:

```text
$ apt-get --version
apt 3.3.3 (amd64)

$ dpkg --audit
(no output, exit 0)

$ apt-cache stats
Total package names: 459

$ /usr/libexec/packagekitd --version
Version 1.4.0

$ /usr/bin/plasma-discover --version
discover 6.7.4
```

This is **ownership and a working local toolchain**; signed OS updates use the
separate Aether update client and development TUF repository, not apt. Aether
still attaches no apt repository: `/etc/apt/sources.list` is comment-only, so
`apt-get update` has nothing to fetch and apt cannot silently pull new packages.
That policy is deliberate, and the [package-manager
documentation](docs/package-manager.md) records the exact versions, patches,
verification and remaining gaps (including the chain packages' missing
`Depends` metadata).

---

## Nimbrel — AI that never phones home

<p align="center">
  <video src="media/videos/01-nimbrel-on-device-ai.mp4" width="880" controls muted loop playsinline></video>
</p>

**No account. No pairing. No network call.** The model runs on the CPU inside
the machine you are watching.

- **Qwen3.5 0.8B (Q4_0)**, served by llama.cpp, 563 MB of weights, Apache-2.0,
  pinned to a single GGUF revision by SHA-256 (`src/nimbrel/model.json`)
- Reached only through **Unix domain sockets** — there is no listening TCP port
- `RestrictAddressFamilies=AF_UNIX` on both services: the engine is
  **kernel-forbidden from opening any IP socket**, so the AI cannot phone home
  even if the model itself wanted to
- A second socket is mode `0666`; every request is authorised by
  `SO_PEERCRED`, so the kernel tells the server which local user asked
- Hardening: dedicated `nimbrel` service account, `NoNewPrivileges`,
  `PrivateTmp`, `PrivateDevices`, `ProtectSystem=strict`, `ProtectHome`,
  `ProtectKernelTunables`, `ProtectControlGroups`, `UMask=0077`,
  `MemoryMax`/`TasksMax` caps, and a `0700` runtime directory for the engine
- Baseline x86-64 CPU build, **no BMI2/AVX/AVX2/FMA requirement, no CUDA**;
  response time depends on hardware and load

Being blunt about the model: **0.8B is small.** It is good enough for
definitions, summaries and light drafting, and it will confidently get things
wrong. That is why Nimbrel labels its own output *"Check important answers"*.
Nimbrel has **no command execution, no network access, and no vision** — by
design, not by omission. Acting on the machine is [Aether Pilot](docs/pilot.md)'s
job instead: a fixed catalog, a person's confirmation, and an audit line.

## The desktop

<p align="center">
  <video src="media/videos/02-aurasearch-and-vector.mp4" width="880" controls muted loop playsinline></video>
</p>

`Super+Space` opens **AuraSearch** — applications, local files, settings, and
inline calculation. **Vector** is Aether's own applications-and-files browser.

<p align="center">
  <img src="media/screenshots/06-login-greeter.png" width="420" alt="Aether login greeter">
  <img src="media/screenshots/09-power-menu.png" width="420" alt="Aether power menu">
</p>
<p align="center">
  <img src="media/screenshots/21-security-center.png" width="420" alt="Aether Security Center, showing what is protected, unverified and unsupported">
  <img src="media/screenshots/20-installer-complete.png" width="420" alt="Aether installer completion">
</p>

## Automatic repair

Aether Repair checks a fixed list of critical desktop files, services and boot
files. If something is damaged, it asks the local **Qwen2.5 0.5B Instruct**
model to choose a repair from a small catalog, checks the answer, and applies
it automatically. If the model is missing or wrong, a rule-based plan applies
the same safe repairs. The model gets no shell and no network socket. The **Aether Restore** desktop
app in the published ISO creates restore points and restores them with the
same local AI planner or a chosen point.

<p align="center">
  <img src="media/screenshots/38-repair-status.png" width="880" alt="aether-repair status in the live session after the automatic repair test">
  <br><sub><code>aether-repair status</code> after the live automatic repair test:
two corrupted files restored by the AI planner.</sub>
</p>

Details and limits: [Automatic repair](docs/repair.md).

## Aether Glass — a softer sound for your desktop

Forty-two original chimes and effects for notifications, devices, power and
more. Generated from source. No borrowed system sounds, no constant click
noises, and your volume and mute preferences stay yours.

[Listen to the preview](media/audio/aether-glass-preview.wav) ·
[Build and install](src/sounds/README.md) · [Deployment status](docs/sounds.md)

**Development update:** Aether Glass is included in the unified 20261006.1
image build. Applications choose which sound events they emit; guest audio
playback still needs confirmation.

Vector also gives application, file and sidebar icons a brief click animation.
The power button has matching feedback; disabling KDE animations disables this
motion. [Animation details](docs/icon-motion.md).

The unified x86_64 image replaces the separate desktop, security, Vector and
local-AI variants. Historical x86 and ARM console prototypes remain archived;
they are not current desktop builds. See [release verification](docs/release-20261006.md).

## Aether Server

Alongside the desktop, Aether is growing a **server edition** — a
console-first image in the spirit of Ubuntu Server with an interactive
**graphical** installer. It configures the network, creates an administrator
with sudo, applies a data-driven **role catalog** (DHCP, NTP, DNS, RADIUS/TACACS+,
syslog, files, databases, web, mail, proxies, virtualization, printing and
more), and can join an Active Directory domain during installation.

The catalog is data, not code: `src/server/roles/catalog.json` drives both the
installer UI and the install backend, so a new server role is a catalog entry
plus a config template. A role whose software is not built into the image is
reported as unavailable rather than failing the install.

Status, roles and design: [`docs/server.md`](docs/server.md). Like the rest of
Aether 0.3, the server edition is work in progress — the catalog and backend
are unit-tested, and nothing has been compiled or booted yet.

## What is actually in the box

| | |
|---|---|
| **Kernel** | Linux 6.18.54-aether4, built in-tree with nftables, AppArmor, Yama, Landlock, FORTIFY, hardened usercopy, I/O IOMMU defaults |
| **Init** | systemd |
| **Display** | KDE Plasma 6 (Wayland default, X11 compatibility session) |
| **Session** | LightDM + a custom Aether greeter |
| **Search** | AuraSearch — first-party launcher and search shell |
| **AI** | Nimbrel + llama.cpp + Qwen3.5 0.8B, fully on-device |
| **Files** | Vector — first-party applications & files browser |
| **Devices** | Aether Devices — plug-and-play manager + hotplug notifications, udev/hwdb policy, driver auto-loading |
| **Security** | nftables default-deny, AppArmor, `aether-security-status`, PAM lockout, cryptsetup/LUKS2 |
| **Secure Boot** | UEFI signed shim → GRUB → UKI, Aether PK/KEK/db enrollment, signed live UEFI media |
| **Backups** | restic 0.19.1, encrypted, user-driven setup, no backup until it succeeds |
| **Package manager** | dpkg 1.23.11, apt 3.3.3, PackageKit 1.4.0, Plasma Discover 6.7.4 — source-built; 459 dpkg-owned packages, no apt repository |
| **Updates** | Signed update client on the development feed at updates.aetherlinux.org with bootstrap trust; production trust not configured; automatic check, approval before install, trial boot |
| **Install** | Interactive x86_64 installer: whole-disk, optional LUKS2, mandatory first-boot password change |
| **Installs** | Beam — concurrent download and verification, one package transaction at a time, resumable |
| **Pilot** | Allowlisted system actions that a person confirms, with a local audit log |
| **Repair** | Aether Repair — integrity checks, a fixed repair catalog, an on-device Qwen2.5 0.5B planner and a rule-based safety net |

<p align="center">
  <img src="media/screenshots/08-vector-applications.png" width="880" alt="Vector showing 23 installed Aether and KDE applications">
</p>

## Every screenshot and video

Everything below was recorded from a **live Aether 0.3 virtual machine** — no
mockups, no design files, no staged dialogs. Full provenance, capture method and
per-file notes are in [`media/README.md`](media/README.md).

### Videos

<p align="center">
  <video src="media/videos/01-nimbrel-on-device-ai.mp4" width="880" controls muted loop playsinline></video>
  <br><sub>01 — Nimbrel answering on-device. 46 s. Nothing leaves the machine.</sub>
</p>

<p align="center">
  <video src="media/videos/02-aurasearch-and-vector.mp4" width="880" controls muted loop playsinline></video>
  <br><sub>02 — AuraSearch and Vector. 26 s. Real synthetic X11 input.</sub>
</p>

<p align="center">
  <video src="media/videos/03-boot-to-desktop.mp4" width="880" controls muted loop playsinline></video>
  <br><sub>03 — The rebuilt ISO booting to the live desktop. 13 s.</sub>
</p>

<p align="center">
  <video src="media/videos/04-package-manager.mp4" width="880" controls muted loop playsinline></video>
  <br><sub>04 — The package-manager chain in the live ISO. 17 s.</sub>
</p>

### Desktop sessions

<p align="center">
  <img src="media/screenshots/34-live-desktop.png" width="880" alt="The Aether 0.3 live desktop from the rebuilt ISO">
</p>

### Package manager

<p align="center">
  <img src="media/screenshots/35-apt-get-version.png" width="880" alt="apt-get 3.3.3 in the live ISO">
</p>
<p align="center">
  <img src="media/screenshots/36-package-manager-chain.png" width="880" alt="456 dpkg packages, packagekitd 1.4.0 and Discover 6.7.4">
</p>

<p align="center">
  <img src="media/screenshots/11-desktop-session.png" width="420" alt="A second desktop session">
  <img src="media/screenshots/24-installed-desktop.png" width="420" alt="First boot from the installed disk">
</p>
<p align="center">
  <img src="media/screenshots/25-desktop-panels.png" width="420" alt="Panel layout">
  <img src="media/screenshots/32-kate-editor.png" width="420" alt="Kate text editor">
</p>
<p align="center">
  <img src="media/screenshots/14-vmware-integration.png" width="420" alt="VMware guest integration in the panel">
  <img src="media/screenshots/31-vector-dark.png" width="420" alt="Vector in the dark colour scheme">
</p>

### AuraSearch and Vector

<p align="center">
  <img src="media/screenshots/08-vector-applications.png" width="880" alt="Vector showing 23 installed applications">
</p>

<p align="center">
  <img src="media/screenshots/02-aurasearch.png" width="420" alt="AuraSearch with an inline calculation">
  <img src="media/screenshots/05-aurasearch-launch.png" width="420" alt="The AuraSearch launcher">
</p>
<p align="center">
  <img src="media/screenshots/04-aurasearch-results.png" width="420" alt="AuraSearch results across apps, files and settings">
  <img src="media/screenshots/07-vector-file-manager.png" width="420" alt="Vector browsing the home directory">
</p>

### Nimbrel

<p align="center">
  <img src="media/screenshots/03-nimbrel-ai.png" width="880" alt="A real on-device answer from Nimbrel">
  <br><sub>Captured from video 01 — same pixels, not a staged capture. Note the
  "Check important answers" label: 0.8B is a small model and it says so.</sub>
</p>

### Greeter, lock screen and power

<p align="center">
  <img src="media/screenshots/06-login-greeter.png" width="420" alt="Aether login greeter">
  <img src="media/screenshots/33-greeter-current.png" width="420" alt="The greeter in its current form">
</p>
<p align="center">
  <img src="media/screenshots/12-caps-lock-warning.png" width="420" alt="Caps Lock warning at the greeter">
  <img src="media/screenshots/27-wrong-password.png" width="420" alt="Rejected sign-in">
</p>
<p align="center">
  <img src="media/screenshots/26-lock-screen.png" width="420" alt="Lock screen clock and actions">
  <img src="media/screenshots/09-power-menu.png" width="420" alt="Power menu with lock, sleep, restart, shut down">
</p>
<p align="center">
  <img src="media/screenshots/10-login-power-menu.png" width="420" alt="Power menu reachable before login">
  <img src="media/screenshots/13-shutdown-confirmation.png" width="420" alt="Shutdown countdown confirmation">
</p>

### Installer

<p align="center">
  <img src="media/screenshots/15-installer.png" width="880" alt="Installer welcome page stating the whole-disk limitation">
</p>

<p align="center">
  <img src="media/screenshots/16-installer-welcome.png" width="420" alt="Installer welcome page">
  <img src="media/screenshots/17-installer-region.png" width="420" alt="Region, keyboard and time zone">
</p>
<p align="center">
  <img src="media/screenshots/18-installer-account.png" width="420" alt="Account, LUKS2 and recovery passphrases">
  <img src="media/screenshots/19-installer-review.png" width="420" alt="Review page confirming erasure of the disk">
</p>
<p align="center">
  <img src="media/screenshots/20-installer-complete.png" width="420" alt="Installation finished, GRUB installed for both platforms">
</p>

### Security and encrypted boot

<p align="center">
  <img src="media/screenshots/21-security-center.png" width="880" alt="Aether Security Center showing what is protected, unverified and unsupported">
  <br><sub>The Security Center reports unverified items as unverified. That is
  the point of it.</sub>
</p>

<p align="center">
  <img src="media/screenshots/22-encrypted-unlock.png" width="420" alt="LUKS2 unlock prompt">
  <img src="media/screenshots/23-security-encrypted-boot.png" width="420" alt="Kernel log from an encrypted boot with AppArmor and Landlock present">
</p>

### Boot

<p align="center">
  <img src="media/screenshots/30-boot-splash.png" width="420" alt="The Aether Plymouth boot splash">
  <img src="media/screenshots/29-boot-menu.png" width="420" alt="The Aether GRUB menu with UEFI entries">
</p>

<details>
<summary>Settings and screen savers</summary>

<p align="center">
  <img src="media/screenshots/28-screensavers.png" width="420" alt="Screen saver previews">
</p>

</details>

## Status

> ### ⚠️ This is a development snapshot, not a distribution release.
>
> Aether is **not finished, not audited, and not certified.** Nothing here is a
> security or compliance claim. Please read this before you install it.

The full per-area breakdown lives in [`docs/verification.md`](docs/verification.md).

**Verified**

- Native source build of Qt, KDE Frameworks, Plasma, desktop applications and
  the printing portal completes on 16 build CPUs
- The package-manager chain (dpkg 1.23.11, apt 3.3.3, PackageKit 1.4.0,
  Discover 6.7.4) is installed in the image; 459 packages are dpkg-owned, and
  `dpkg --audit` / `apt-get check` exit clean in the live ISO
- The signed update client verifies the development repository over HTTPS with
  pinned bootstrap trust; `aether-update check` in the extracted image root
  returned `state: up-to-date` with 0 pending packages
- VMware Workstation: the 16 December ISO includes source-built open-vm-tools.
  Host resolution requests changed the live desktop to 1000x650, 1152x864,
  1440x900, 1024x768 and back to 1280x800. An earlier ISO without open-vm-tools
  stayed at 1280x800 and reported the missing components.
- GMP / MPFR / MPC rebuilt for a baseline x86-64 CPU; upstream test suites pass
  (198 MPFR tests, 75 MPC tests)
- UEFI disk boot: graphical login, wrong-password rejection, **mandatory
  first-boot password change**, Plasma Wayland, DHCP, DNS, verified HTTPS,
  printing portal, captured audio
- AuraSearch opens, calculates `2+2=4`, launches apps, finds indexed files
- Screen lock and password unlock; reboot preserves the changed password;
  clean shutdown
- Native Tesseract OCR recognises a generated English test image
- The released VMDK passes `qemu-img compare` against the detached raw image:
  *Images are identical*
- **Secure Boot**: signed shim, GRUB and UKI booted under OVMF with firmware
  Secure Boot enabled and the Aether db enrolled; the same signed chain booted
  an installed disk to `aether login:`, and the signed live ISO booted to the
  live desktop. VMware Workstation 26.0.1 and VirtualBox 7.2.22 also booted the
  signed ISO and an installed disk to `aether login:` with Secure Boot enabled.
  Legacy BIOS live boot also passed.

**Not verified**

- **No physical hardware.** Every result is from virtualised or emulated CPUs
- **Plug-and-play devices** are implemented in source (udev policy, device
  manager, hotplug notifications, kernel driver classes) but **not yet compiled
  into an image or boot-tested** — no hardware support claim exists
- **x86_64 only.** i686, ARM64 and Raspberry Pi desktop images are not built or
  updated. (`x64` and `x86_64` are the same architecture.) See
  [ARM64 status](docs/arm64.md) for what exists and what is missing.
- **Beam and Pilot are not in any image.** Both are implemented in source and
  unit-tested offline; nothing has been compiled into an image or booted.
- **Secure Boot** is implemented for UEFI Aether media and installs when the
  Aether key is enrolled. Physical hardware, firmware other than
  OVMF/VMware/VirtualBox, production key revocation, and the installer's GUI
  enrollment action are still unverified. A disposable OVMF lab fixture now
  executes signed dbx and SBAT revocation mechanisms with test keys; it is not
  a shipped revocation feature. Kernel module signatures are *not enforced*.
- BIOS unlock automation is **intermittent** and is not marked as passing; UEFI
  is the recommended configuration
- Native VMware/VirtualBox clipboard and drag-drop are only partially verified.
  The user confirmed VMware clipboard and drag-and-drop on an earlier guest. The
  16 December ISO was not rechecked for them, and VirtualBox remains untested.

## Secure Boot

Aether has a real UEFI Secure Boot chain: firmware verifies a signed shim,
shim verifies signed GRUB, and GRUB chainloads a signed unified kernel image.
The installer enrolls Aether's public PK/KEK/db hierarchy in firmware Setup
Mode, using `efi-updatevar` through `pkexec`, then installs the signed chain.
The live ISO uses the same chain for UEFI; BIOS live media uses normal
kernel/initramfs entries because BIOS has no Secure Boot.

The private keys stay outside the repository and outside every image. The
installed signed UKI embeds a generic initramfs and discovers
`LABEL=AETHER_ROOT`; it can unlock an optional LUKS2 `AETHER_CRYPT` volume and
activate LVM before mounting the root. `/boot` remains unencrypted. Boots are
verified under QEMU/OVMF, VMware Workstation 26.0.1 and VirtualBox 7.2.22;
physical firmware, including physical encrypted-root installs, has not been
certified. The encrypted lab rerun used source-built cryptsetup/LVM, but its
staged runtime still had labelled host-library fallbacks; a release asset
requires a complete source runtime with no fallbacks. Production revocation,
TPM attestation and key custody are not production-grade. A disposable OVMF fixture exercises signed dbx and SBAT
revocation without the release keys. See [Secure Boot details](docs/secure-boot.md)
for enrollment steps, evidence, the lab fixture and limits, and the
[physical UEFI Secure Boot test plan](docs/secure-boot-physical-test-plan.md)
for the real-hardware procedure.

## What is not done

Stated plainly, because a project that hides this is not worth trusting:

- ❌ No **production update repository**. The signed update client and
  development TUF repository at `https://updates.aetherlinux.org/aether` are
  configured with bootstrap trust only; production release trust remains
  unconfigured. The image has a 459-package dpkg database, but the chain
  packages carry no `Depends` metadata and there is no apt repository, so
  package upgrades through apt are not supported yet.
- ❌ No **ARM64**, i686 or Raspberry Pi desktop image
- ❌ No in-app Pilot confirmation pane; confirmed actions run through
  `aether-pilot` and Aether Settings, and Beam's only queue view is its receipt
- ❌ No production **Secure Boot key custody, rotation or revocation**; the
  Aether db key is a build-host key, not an HSM-backed release root. A
  disposable OVMF lab fixture exercises signed dbx and SBAT revocation with
  test keys, but it is not a production revocation process.
- ❌ No **TPM** enrollment or attestation
- ❌ **Most desktop apps are still unconfined** by AppArmor
- ❌ Installer is **whole-disk only** — it does not convert an existing install
- ❌ `/boot` is **not encrypted**; hibernation is disabled
- ❌ Backup credentials are root-readable local files, so root compromise
  exposes them
- Firmware controls are included through fwupd, but physical flashing and
  microcode coverage are not verified; a maintained browser remains outstanding.
- ❌ SSH is **not installed** by this build
- ❌ No accessibility, FIDO, biometric or multi-user lock-boundary testing

## Documentation

Start at the **[Aether documentation hub](docs/README.md)** for setup, features,
security, updates and developer guides.

- [Change log](CHANGELOG.md)
- [Getting started](docs/getting-started.md)
- [Package manager: versions, patches and limits](docs/package-manager.md)
- [Automatic repair](docs/repair.md)
- [Screenshot gallery](docs/screenshots.md)
- [Current features and verification](docs/modern-desktop-20261006.md)
- [VMware and VirtualBox](docs/guest-integration-status.md)
- [Building Aether](docs/build.md)
- [Update and recovery documentation](src/updates/README.md)

## Repository layout

```
docs/           architecture, build, verification, roadmap
media/          screenshots and videos (all recorded from a real Aether VM)
src/desktop/    Vector, greeter, installer, Plasma shell + power menu
src/server/     server edition: role catalog, installer, install backend
src/nimbrel/    on-device AI client, gateway, engine wiring
src/beam/       concurrent application installation
src/pilot/      confirmed, logged system actions for the assistant
src/repair/     automatic system repair and local AI planner
src/security/   firewall, AppArmor, PAM, backups, security tooling
src/updates/    GnuPG signing + TUF repository and client
src/assets/     wallpapers, colour schemes, screensavers, Plymouth, layouts
```

## Source code

See the [0.3.0 release assets](https://github.com/Shadowman8080/Aether/releases/tag/0.3.0) for the **Corresponding Source**:

- `aether-0.3-corresponding-source.tar.gz` — the complete, verifiable source
  (build system, configs, overlays, all Aether-authored patches) plus an
  upstream component manifest. This is intended to satisfy GPL-3.0 section 6.
- `aether-0.3-upstream-sources.00.tar.part` and `.01.tar.part` — the full set of
  unmodified upstream source archives (3.0 GB total), with
  `RECONSTRUCT.sh` to reassemble them. Required for recipients who cannot
  reliably obtain every upstream archive from its original location.

The smaller `aether-0.3-desktop-sources.tar.gz` and `aether-nimbrel-sources.tar.gz`
remain available for reference, but **do not** by themselves constitute the
complete Corresponding Source. The repository's `src/` directory contains
Aether's own application code. It does not include the 6 GB of upstream build
inputs; those are distributed only via the release assets above.

> **Licensing note.** Aether's own code and assets are **GPL-3.0-or-later**.
> The Linux kernel and some other base components are **GPL-2.0-only**, which is
> *not* compatible with GPL-3.0. Those components keep their own licences, and
> the distribution as a whole ships under the corresponding per-component terms.
> See [`docs/licensing.md`](docs/licensing.md).

## Contributing

Aether is early and the build system is opinionated. Read
[`CONTRIBUTING.md`](CONTRIBUTING.md) first — it explains what will and will not
be accepted, and the security rules are not optional.

## Automated checks

[Source regression CI](https://github.com/Shadowman8080/Aether/actions/workflows/regressions.yml)
runs package-signature, metadata, privacy and other focused regression tests.
A separate manually dispatched image workflow checks BIOS and UEFI boot against
a reviewed ISO digest. These checks do not certify physical hardware or replace
installer, recovery and guest-integration testing for each release.


---

*Aether Linux 0.3 · development snapshot · not a release · not certified.*
