# Aether documentation

Welcome to Aether's documentation. Start here to try the desktop, understand its
features, or work on the source. **Aether is a work in progress.** The current
image is the **0.3.3 package-manager development snapshot** for x86_64 (also
called x64), first published 29 November 2026 and rebuilt 31 December 2026
and 1 January 2027 with Aether Repair/Restore, open-vm-tools userspace, the
signed update client and manual disk partitioning on the migrated 459-package
root.

[Website](https://shadowman8080.github.io/Aether/) · [Project home](../README.md) · [Development downloads](https://github.com/Shadowman8080/Aether/releases/tag/0.3.3-dev.20261129)

## Start using Aether

- [Getting started](getting-started.md): downloads, VMware setup, login and first steps.
- [Package manager](package-manager.md): dpkg 1.23.11, apt 3.3.3, PackageKit,
  Discover, the exact build patches and what is still missing.
- [Screenshot gallery](screenshots.md): desktop, package manager, installer,
  encryption and boot captures from a running Aether VM.
- [Current features and verified results](modern-desktop-20261006.md): Settings,
  applications, local AI, recovery and the limits of current testing.
- [VMware and VirtualBox integration](guest-integration-status.md): clipboard,
  mouse integration and host settings.
- [Nimbrel local AI](../src/nimbrel/README.md): how the assistant works and its limits.
- [Installing several applications at once](beam.md): parallel preparation, one
  package transaction at a time.
- [Aether Pilot](pilot.md): Copilot-style actions that a person confirms and the
  machine records.
- [Sounds](sounds.md) and [icon motion](icon-motion.md): desktop feedback and reduced motion.

## Security, updates and recovery

- [Automatic repair and system restore](repair.md): Aether checks critical
  files, keeps verified restore points, and lets the on-device model pick a safe
  fix or an earlier point.
- [Update and recovery implementation](../src/updates/README.md): signed metadata,
  package verification, trial systems and automatic checks.
- [Release signing-key setup](../src/updates/LOCAL-KEY-SETUP.md): operator procedures
  for establishing release trust. Ordinary users do not need publisher keys.
- [Security implementation](../src/security/SECURITY.md): protection mechanisms and limitations.
- [Physical UEFI Secure Boot test plan](secure-boot-physical-test-plan.md):
  enrollment, signed live boot, install, revocation and recovery checks on real
  hardware.
- [Printable Secure Boot checklist](secure-boot-physical-checklist.html) and
  [JSON evidence template](secure-boot-evidence-template.json): field forms for
  recording a physical test run.
- [Optional USB protection](usb-protection.md): next-image trial and recovery instructions.
- [Report a vulnerability](../SECURITY.md): the project's reporting policy.

Production OS update trust is not configured. The current development image
carries bootstrap trust for the development update feed at
`https://updates.aetherlinux.org/aether`; automatic checks do not mean a
production update feed is available. Flatpak sources are a separate, explicit opt-in.

## Build and contribute

- [Build overview](build.md) and [current build recipes](../build/modern-20261006/README.md).
- [System architecture](architecture.md).
- [Contributing](../CONTRIBUTING.md), [code of conduct](../CODE_OF_CONDUCT.md)
  and [licensing](licensing.md).
- [Screenshots and videos](../media/README.md), including the
  [documentation gallery](screenshots.md).

## Release records and future work

- [Change log](../CHANGELOG.md) lists the changes in each published snapshot,
  image rebuild and source update.
- [0.3.3 package-manager release record](release-20261129.md) is the current
  validation summary: exact versions, the live-image checks and the limits.
- [Next-release work log](next-release-20261007.md): accepted scope, candidate results and outstanding work.
- [0.3.2 development record](release-20261116.md) covers the previous refreshed
  image; its release includes `VERIFICATION.json` and `SHA256SUMS`.
- [0.3.1 build record](release-20261006.md) describes an unpublished, superseded draft.
- [Earlier 0.3 verification](verification.md) and [original roadmap](roadmap.md)
  provide historical context; consult the current record for completed work.
- [Encrypted OVMF source-runtime record](verification/20261113/encrypted-ovmf.json)
  records the encrypted backend and both-passphrase boot evidence.

The desktop currently targets x86_64. Historical x86 and ARM prototypes are not
current desktop ports — see [ARM64 status](arm64.md) for exactly what exists. VM
tests do not certify physical hardware. Secure Boot has QEMU/OVMF, VMware
Workstation and VirtualBox boot evidence; physical hardware remains untested.
See [Secure Boot](secure-boot.md) and the
[physical test plan](secure-boot-physical-test-plan.md).

## Improving these docs

Documentation lives in this repository's `docs/` folder, with implementation
notes beside the relevant source. Submit corrections through the contribution
process and identify the Aether version being described. Keep links relative so
navigation works both on GitHub and in a checkout.
