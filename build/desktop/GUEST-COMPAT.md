# VMware and VirtualBox guest compatibility

What the Aether 0.3 image provides inside a virtual machine, and how to install
the vendor tools. Kernel drivers are part of the image. The x86_64 graphical
desktop image also includes open-vm-tools userspace. VirtualBox Guest Additions
are not preinstalled.

## Kernel drivers (built in)

`build-desktop-kernel.sh` builds and *asserts* these options, so an image that
misses one fails its kernel stage instead of shipping silently:

| Option | What it provides |
| --- | --- |
| `CONFIG_MOUSE_PS2_VMMOUSE=y` | absolute pointer: cursor crosses the VM boundary without Ctrl+Alt |
| `CONFIG_VMWARE_VMCI=y` | VMware host/guest RPC channel used by vmtoolsd |
| `CONFIG_VMWARE_VMCI_VSOCKETS=y`, `CONFIG_VSOCKETS=y` | vsock transport for guest operations |
| `CONFIG_VMWARE_BALLOON=y` | memory balloon driver, lets the host reclaim guest RAM |
| `CONFIG_VMXNET3=m` | VMware paravirtual network adapter |
| `CONFIG_DRM_VMWGFX=m` | VMware SVGA/KMS display driver, resizing and 3D |
| `CONFIG_VBOXGUEST=y` | VirtualBox guest core, shared folders and guest properties |
| `CONFIG_VBOXSF_FS=y` | VirtualBox shared folders |
| `CONFIG_DRM_VBOXVIDEO=y` | VirtualBox display resizing and KMS |

Display, mouse integration, networking and shared folders work with these alone.
Clipboard sharing, drag-and-drop and dynamic resizing of the *desktop* need the
vendor userspace below. The x86_64 live desktop includes open-vm-tools for
VMware; the sections below cover VirtualBox and other images.

## Installing the vendor tools

The image ships a build-ready kernel tree, because both installers compile
modules against the running kernel:

- `/usr/src/linux-6.18.54` — the exact source plus `Module.symvers`, `.config`
  and generated headers from the build that produced the running kernel
  (installed by `scripts/install-guest-build-support.sh`)
- `/usr/lib/modules/6.18.54-aether3/build` and `.../source` — symlinks the
  installers look for
- `gcc`, `make`, `perl`, `pkg-config` and the X11/xcb development headers

### VirtualBox Guest Additions

Mount the Guest Additions ISO inside the guest and run:

```sh
sudo ./VBoxLinuxAdditions.run
```

`vboxguest`, `vboxsf` and `vboxvideo` already exist in the kernel, so the
installer only builds its userspace (`VBoxService`, `VBoxClient`,
`mount.vboxsf`). If it warns that the X11 drivers were skipped, the Xorg server
headers are absent; the desktop itself keeps working through `vboxvideo` KMS,
and clipboard support still comes from `VBoxClient`.

Host side, for the features to reach the guest: enable **Shared Clipboard =
Bidirectional**, **Drag and Drop = Bidirectional**, **Mouse Integration**, and
select **VMSVGA** graphics.

### VMware Tools

The x86_64 graphical desktop image includes source-built open-vm-tools
13.1.0-25218885. It supplies `vmtoolsd`, `vmware-user-suid-wrapper`, the
clipboard/drag-and-drop plugin and the display resolution plugin. Do not run
the VMware Tools installer to add them; the kernel modules are already in the
image.

open-vm-tools starts its guest services only when `systemd-detect-virt --vm`
reports `vmware`. In an X11 session, the user daemon loads the resolution
plugin so VMware can set the guest resolution to match the VM window. The
2026-12-16 ISO was tested at 1000x650, 1152x864, 1440x900, 1024x768 and
1280x800. The desktop reflowed at each size. The test used the host
`MKS SetGuestResolution` command, not a drag of the VM window.

On an image without open-vm-tools, the desktop still boots with `vmwgfx` at
1280x800. `aether-vmware-tools` reports the missing components. The guest
services are inactive. Host resolution requests do nothing, and clipboard and
drag-and-drop do not work. To add open-vm-tools, use an installed system or
build a new image with the userspace. Changes on the read-only live ISO
disappear after reboot.

The first boot already selects the **X11** session under VMware, because
open-vm-tools clipboard and drag-and-drop exist only in X11; Wayland gets
neither. `aether-vmware-tools` reports what is present:

```sh
aether-vmware-tools            # hypervisor, components, services, session
sudo aether-vmware-tools enable  # start services, select the X11 session
aether-vmware-tools check      # exit non-zero unless integration is active
```

`aether-vmware-tools` only inspects and enables; it installs nothing and makes
no network request. When open-vm-tools components are absent, the image stage
prints a message and continues. It disables the VMware guest services and
keeps the X11 session pinning instead of failing the build.

## Live ISO versus installed system

The live ISO mounts its root as a read-only squashfs. Installing either vendor
toolset there compiles modules into a filesystem that disappears on reboot, so
run the installer on the installed system (or accept that the live session
loses it). The kernel drivers, display, pointer and networking work in both.

VirtualBox's default **VMSVGA** graphics adapter is driven by `vmwgfx`, the same
driver used for VMware; `vboxvideo` covers the older VBoxSVGA/VBoxVGA choice.

## Status

The x86_64 live ISO booted in VMware Workstation with the in-kernel drivers and
the source-built open-vm-tools userspace. Host resolution changes worked at the
five sizes listed above. On the 2027-01-01 local rebuild, the live desktop
booted without a serial port and kept the 1718x920 size VMware requested
(KScreen autoload disabled); the desktop filled the VM window. The earlier ISO without open-vm-tools booted at a
fixed 1280x800 and reported the missing components. The current ISO has not
been tested with the VMware vendor installer, and VirtualBox Guest Additions
have not been installed or boot-tested in this image. The user confirmed
clipboard and drag-and-drop on an earlier guest; they were not rechecked on
this ISO. The image includes no VirtualBox userspace. When open-vm-tools
components are absent, the image configuration prints a message and keeps the
X11 session pinning instead of failing the build.
