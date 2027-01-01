# Guest integration status

The source tree bundles open-vm-tools desktop integration and VirtualBox Guest
Additions. Their presence in source does not prove that a particular installed
image contains the latest configuration or has working host/guest transfers.

The LightDM boot hook now selects the X11 compatibility session for both VMware
and VirtualBox (`systemd-detect-virt` reports `oracle`). Previously it selected
X11 only for VMware, while the VirtualBox desktop helper refused to start outside
X11. The existing managed configuration filename retains `vmware` for upgrade
compatibility. Other hypervisors retain their normal session defaults.

The guest kernel configuration enables `CONFIG_MOUSE_PS2_VMMOUSE` and
`CONFIG_VBOXGUEST`. These must also be present in the **running** kernel. A system
Tools daemon alone does not establish working clipboard integration; the logged-in
desktop helper must run too.

Host settings also apply:

- VMware: enable copy/paste and drag-and-drop in Guest Isolation; enable automatic
  mouse grab/ungrab and guest autofit in the host application preferences.
- VirtualBox: enable Mouse Integration, select a USB Tablet pointing device and
  VMSVGA graphics, and enable bidirectional Shared Clipboard and Drag and Drop.
  Do not confuse seamless-window mode with automatic mouse release.

See [Broadcom's clipboard guidance](https://knowledge.broadcom.com/external/article/320995)
and [Oracle's Guest Additions guide](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/guestadditions.html).

Validation on October 6, 2026: the generated boot hook was exercised in an isolated
fixture for VMware, VirtualBox, KVM and no hypervisor, including repeated runs and
preservation of an unrelated user setting. This is not a guest boot test.
Installation into the user's running VM, kernel verification, bidirectional text
and file transfer, automatic pointer release and resizing remain unverified.
The updated image builds and boot checks are recorded in [release verification](release-20261006.md).

The current VMware guest was subsequently verified on kernel build #9 with
`CONFIG_MOUSE_PS2_VMMOUSE=y`, an absolute VMMouse device, an X11 desktop and the
`vmtoolsd -n vmusr` helper. The user confirmed bidirectional clipboard sharing
and automatic mouse release after enabling host auto-grab/ungrab and disabling
gaming mouse mode. VirtualBox end-to-end testing remains outstanding.

Validation on December 16, 2026: the x86_64 live ISO includes source-built
open-vm-tools 13.1.0-25218885 with the clipboard and resolution plugins. In
VMware Workstation, the live X11 desktop started at 1280x800. The host command
`MKS SetGuestResolution` changed the guest resolution to 1000x650, 1152x864,
1440x900, 1024x768 and back to 1280x800. The desktop reflowed correctly at each
size. This test did not drag the VM window to exercise automatic fit. The ISO
patch fixes output names and new-mode timing for the Xorg modesetting driver.

The earlier ISO without open-vm-tools started at 1280x800. Its guest services
were inactive, `aether-vmware-tools` reported the missing components as
`MISSING`, and host resolution requests did not change the screen. Clipboard
and drag-and-drop were also absent. An image without open-vm-tools keeps the
X11 session pinning and boots normally, but it cannot fit the VM window.

Validation on January 1, 2027: a locally rebuilt live ISO without a serial
port booted in VMware Workstation to the X11 desktop. The host log showed
VMware Tools version 13344 type 4, `toolbox-dnd` 13.1.0.0.25218885 and
`guestInfo.detailed.data`. KScreen's KDED daemon had reset the resolution from
1718x920 to 1280x800 seconds after open-vm-tools set it; with
`[Module-kscreen] autoload=false` in `/etc/xdg/kded5rc`, the guest stayed at
1718x920 and the desktop filled the VM window. On a diagnostic boot of the
same image content (before that setting), `aether-vmware-tools` reported all
components present, both guest services active and the user daemon running.
Dragging the VM window, clipboard and drag-and-drop, display-setting tools and
installed-system behavior were not rechecked on this ISO.
