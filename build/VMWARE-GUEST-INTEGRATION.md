# VMware guest integration

How Aether behaves inside VMware Workstation, ESXi or Fusion, and what is
required for copy/paste, drag-and-drop, the seamless pointer and display
resolution. The x86_64 desktop ISO includes open-vm-tools userspace.

## Components

- **open-vm-tools 13.1.0-25218885**, source-built with the desktop build (see
  `build/desktop/scripts/build-desktop-vmtools.py`).
  - The x86_64 graphical desktop image includes `vmtoolsd`,
    `/usr/bin/vmware-user-suid-wrapper` and the GTK3 desktop plugins
    `libdndcp.so` (clipboard and drag-and-drop) and `libresolutionSet.so`
    (display resolution).
  - Graphless/console and ARM64 images build open-vm-tools with `--without-x`.
- **vmtoolsd.service** and **vmware-vmblock.service** start only when
  `systemd-detect-virt --vm` reports `vmware`. If the userspace components are
  absent, these units are not installed; the image keeps only the X11 session
  pinning.
- **`/usr/bin/aether-vmware-tools`** reports the integration state and, with
  `enable`, starts the services and selects the X11 session. It installs nothing
  and makes no network request.

## Display resolution (auto-fit)

In an X11 session, the user daemon loads `libresolutionSet.so`. The plugin uses
RandR 1.2 to answer VMware resolution requests. VMware can then set the guest
resolution to match the VM window.

Aether patches open-vm-tools for the Xorg modesetting driver. The patch accepts
`Virtual-1` to `Virtual-8` output names, handles the extra CRTC that modesetting
exposes with no output and adds timing values to new modes. Without the timing
values, Xorg modesetting rejects a new size and the screen stays black.

The 2026-12-16 ISO started at 1280x800. The host command
`MKS SetGuestResolution` changed it to 1000x650, 1152x864, 1440x900 and
1024x768. Each size showed the desktop with reflowed panels. A final request
returned it to 1280x800. The test did not drag the VM window to test automatic
fit. The command sends the same host-side resolution request.

KScreen's KDED daemon (`KScreen 2`) resets the mode to its stored preferred
mode (1280x800 on vmwgfx) a few seconds after open-vm-tools changes it.
`build/desktop/scripts/configure-vmware-desktop.py` writes `/etc/xdg/kded5rc`
with `[Module-kscreen] autoload=false`, so the daemon does not auto-start and
the host-requested size stays. This applies to X11 sessions of the image. The
KScreen backend service (`plasma-kscreen.service`) is unchanged. Wayland
sessions are not affected because KWin manages outputs there. Display-setting
tools and saved-layout restore on installed X11 systems were not tested.

### When open-vm-tools is absent

The desktop still starts on the in-kernel `vmwgfx` driver at 1280x800. The
image pins the X11 session, but no guest daemon answers host resolution
requests. A VMware resolution request has no effect, so the screen stays at
1280x800 and the guest does not fit the VM window. `aether-vmware-tools`
reports `MISSING` for the missing components, and `aether-vmware-tools check`
exits non-zero. The `vmtoolsd` and `vmware-vmblock` services are not active.
Clipboard sharing and drag-and-drop also do not work.

The earlier ISO without open-vm-tools showed this behavior: the live desktop
started at 1280x800, the tool reported the missing components, and host
resolution changes had no effect. The display stayed fixed at 1280x800.

## Session requirement: X11

Host <-> guest copy/paste and drag-and-drop in open-vm-tools use the X11
selection/clipboard model. They do **not** work in a Wayland session; this is an
upstream limitation (open-vm-tools issues #660, #721, #792; KDE bug 510225), not
an Aether defect. Installing any VMware Tools variant does not change it.

Aether therefore runs the X11 session on VMware:

- The greeter preselects `plasmax11` when `/sys/class/dmi/id/sys_vendor`
  contains `VMware`.
- `/usr/libexec/aether-guest-display-setup` writes
  `/etc/lightdm/lightdm.conf.d/60-aether-vmware-session.conf` before LightDM
  starts, pinning the default session to X11 on VMware.
- `/usr/bin/aether-vmware-tools enable` writes the same default again, so a
  user who has drifted to Wayland can recover with one command.
- LightDM stores the last chosen session per user in `~/.dmrc` as `Session=`
  (capital S), and that value overrides the seat default. A guest that once
  logged in to Wayland therefore keeps starting Wayland no matter what the
  seat default says. On VMware, both `/usr/libexec/aether-guest-display-setup`
  (at LightDM start) and `aether-vmware-tools enable` rewrite `<home>/.dmrc`
  `Session=` to the X11 key, so a saved Wayland choice cannot keep clipboard
  broken. This is the bug that produced the first support report.

The desktop integration autostarts through
`/etc/xdg/autostart/vmware-user.desktop`, whose `Exec` is
`/usr/bin/aether-vmware-session`. That wrapper exits unless the hypervisor is
VMware and the session type is `x11`, then executes
`/usr/bin/vmware-user-suid-wrapper`.

## Seamless pointer

The ungrabbed pointer (the cursor crossing between host and guest without
Ctrl+Alt) needs the absolute-pointer device that the hypervisor exposes.

Aether enables the **in-kernel** driver:

```
CONFIG_MOUSE_PS2_VMMOUSE=y
```

in every x86/x86_64 guest kernel configuration and enforces it in the kernel
build scripts. The kernel driver works with `xf86-input-libinput` in both X11
and Wayland.

The userspace `xf86-input-vmmouse` driver is intentionally **not** built. It is
not in BLFS 13.1, and upstream's `MOUSE_PS2_VMMOUSE` help text requires that the
kernel driver and the userspace driver not be mixed. The userspace driver is
also x86-only.

The option depends on `X86 && HYPERVISOR_GUEST`, so it cannot be enabled on
ARM64. ARM64 guest images have no seamless pointer; use Ctrl+Alt to release the
pointer.

## Using `aether-vmware-tools`

```sh
aether-vmware-tools            # status: components, services, session
sudo aether-vmware-tools enable  # start services, select the X11 session
aether-vmware-tools check      # exit non-zero unless integration is active
```

Typical results:

- `MISSING .../libdndcp.so` on a console or ARM64 image is expected: those
  profiles build open-vm-tools without X11 and have no clipboard feature.
- On an image without open-vm-tools userspace, all components report `MISSING`.
  Display auto-fit and clipboard do not work. This is expected for console and
  ARM64 images.
- `user daemon: not running` in an X11 session means the session autostart did
  not run; `sudo aether-vmware-tools enable`, then log out and back in.
- `XDG_SESSION_TYPE: wayland` is the one case no VMware tool can fix. Log out and
  choose the X11 entry.

## Verification status

Verified on the 2027-01-01 locally rebuilt live ISO in VMware Workstation
(BIOS VM, no serial port):

- The live desktop booted to the X11 session. The host log showed VMware Tools
  registered as version 13344, type 4, `toolbox-dnd: Version:
  13.1.0.0.25218885` and `guestInfo.detailed.data`.
- When the user daemon connected, VMware sent `Resolution_Set 1718 920`. The
  guest changed from 1280x800 to 1718x920 and stayed there; before the fix it
  reverted 2-10 seconds later. A screenshot showed the Aether desktop filling
  the VM window.
- On a diagnostic boot of the same image content (before the KScreen setting),
  `aether-vmware-tools` reported every component present, `vmtoolsd.service`
  and `vmware-vmblock.service` active, and the user daemon running.
- Not verified on this ISO: dragging the VM window to another size, clipboard
  and drag-and-drop, display-setting tools, installed-system behavior.

Verified on the 2026-12-16 x86_64 live ISO in VMware Workstation:

- The ISO booted to the live X11 desktop and answered host resolution
  requests.
- `MKS SetGuestResolution` changed the guest resolution from 1280x800 to
  1000x650, 1152x864, 1440x900, 1024x768 and back to 1280x800. The host
  framebuffer size changed at each step, and the desktop rendered correctly.
- The host `vmware.log` recorded `Tools_SetGuestResolution: Sending rpcMsg =
  Resolution_Set` for the requests.

Verified on the earlier ISO without open-vm-tools:

- The live desktop started at 1280x800.
- `aether-vmware-tools` reported the missing components as `MISSING`.
- The guest services were inactive and host resolution requests had no
  effect. The screen stayed at 1280x800.
- Clipboard and drag-and-drop were absent.

Not verified on the 2026-12-16 ISO:

- Dragging the VM window and watching automatic fit follow the window. The test
  used the host resolution command directly.
- Copy/paste and drag-and-drop on this ISO. The user confirmed these on an
  earlier guest with an X11 session.
- Installed-system behavior and VirtualBox.

Do not claim physical-hardware or non-VMware hypervisor support.

## Shared folders

`vmhgfs-fuse` is present in every profile. `build/next` also ships
`aether-mount-share`, which mounts a named host share under
`/mnt/aether-shares/`. Aether shares no folder automatically.
