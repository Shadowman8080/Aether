# Getting started with Aether

[Documentation home](README.md)

Aether 0.3.3 is a development snapshot. Use a virtual machine for evaluation and
keep backups of important files. The current desktop target is x86_64; x64 is
another name for the same architecture.

## Choose a download

Open the [0.3.3 development release](https://github.com/Shadowman8080/Aether/releases/tag/0.3.3-dev.20261129).

- **ISO (1.99 GiB):** boot a live desktop or start the installer. Live-session
  changes are lost on shutdown unless you install to a disk.
- **Checksums:** compare the ISO with the release's `SHA256SUMS`. These hashes
  detect corruption; they are not release signatures.

The 0.3.3 release contains the ISO only. The previous 0.3.2 release still has a
VMware/VirtualBox disk bundle (`-vm.tar.xz`) for that older image, which predates
the source-built package-manager chain.

## Start the live ISO in a virtual machine

1. Create a new x86_64 VM with a 20 GiB virtual disk and BIOS firmware. The
   tested configuration used four virtual CPUs and 6 GiB RAM. Attach the ISO as
   the optical drive.
2. Start the VM. The live session loads the full Aether desktop from the ISO.
3. Sign in with the public development credentials below.

- Username: `aether`
- Password: `aether2026`

These credentials apply to the clean downloadable image. An existing personal
installation keeps its own account settings. Choose your own password when installing.

For automatic mouse release, set VMware's input preferences to automatically
grab/ungrab the mouse and set mouse optimization for games to **Never**.

The x86_64 live ISO includes open-vm-tools. In an X11 session, enable guest
autofit in VMware to make the guest resolution match the VM window. The
2026-12-16 image changed resolution correctly at 1000x650, 1152x864, 1440x900
and 1024x768 in a VMware Workstation test. If open-vm-tools is absent, the
desktop stays at 1280x800. `aether-vmware-tools` reports the missing
components, the guest services stay inactive, and auto-fit and clipboard do
not work. See [guest integration](guest-integration-status.md) for helper
checks and limits.

For VirtualBox, create a 64-bit Linux VM, attach the ISO, leave the firmware on
BIOS, select VMSVGA and a USB Tablet, and enable Mouse Integration. UEFI/OVMF
graphical output is unconfirmed for this snapshot. Native VirtualBox
interactions have not been certified for this snapshot.

## Explore the desktop

- Open **Aether Settings** for first-run guidance, performance, privacy,
  accessibility, applications and update/recovery controls.
- Press **Super+Space** for AuraSearch. Use **Vector** to browse applications and files.
- Open **Nimbrel** for on-device AI. Its small model can make mistakes; check
  important answers. Folder indexing is opt-in and does not automatically send
  documents to the model.
- Discover 6.7.4 and PackageKit are installed. The store was not exercised
  against a remote catalog, and no package repository is attached, so the image
  cannot fetch new software. Flatpak remains a separate, explicit opt-in.

## Installation and updates

The disk setup page offers **Erase disk and install Aether** or **Manual
partitioning**. Manual partitioning shows the selected disk's partitions and
lets you create a new GPT or MBR partition table, add, edit and delete
partitions, choose Ext4/Ext3/Ext2/Swap/FAT32 or a BIOS boot partition, set `/`,
`/boot` or `/boot/efi`, and keep an existing EFI partition. It does not resize
partitions or install alongside another operating system. Select only a
disposable or backed-up target. The review page and the final confirmation
dialog list the disk or partitions that will be formatted and warn that their
data cannot be recovered. Disk encryption is an installer option. On UEFI, the
installer can enroll Aether's Secure Boot key when firmware is in Setup Mode
and then installs a signed shim, GRUB and UKI. BIOS installs do not use Secure
Boot. `/boot` is not encrypted. See [Secure Boot](secure-boot.md) for the
enrollment steps and limits.

Aether checks for OS updates automatically and asks before installation. The
published 0.3.3 image carries development bootstrap trust for the development
feed at `https://updates.aetherlinux.org/aether`; production release trust is
still not configured. The image has a real dpkg database of **459 packages**,
written by dpkg 1.23.11, with `dpkg --audit` and `apt-get check` clean. The
chain packages carry no `Depends` metadata and no apt repository is attached, so
package upgrades through apt are not supported yet. Do not add a distribution
repository or update the image in place.

[2026-11-29 release notes and known limitations](release-20261129.md) explain what
has been verified. Keep your previous image and backups when evaluating a new build.
