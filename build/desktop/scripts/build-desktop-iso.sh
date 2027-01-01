#!/bin/bash
# Assemble the native Aether root and source-built GRUB into a live desktop ISO.
set -euo pipefail
if [ "${AETHER_ISO_NS:-}" != 1 ]; then
 exec unshare --mount --propagation private env AETHER_ISO_NS=1 bash "$0"
fi
base=/opt/aether
root=$base/desktop-system
stage=$base/build/desktop-iso
initrd=$base/build/desktop-initrd
out=$base/images/aether-0.3-x86_64-desktop.iso
exec 9>"$base/build/native-desktop/build.lock"
flock -n 9 || { echo 'A native build is still running.' >&2; exit 1; }
source=$(findmnt -n -o SOURCE --mountpoint "$root")
[[ "$source" == /dev/loop*p3 ]]
[[ "$(losetup -n -O BACK-FILE "${source%p3}")" == "$base/build/aether-0.3-system.raw" ]]
test -x "$root/usr/bin/plasmashell"
test -x "$root/usr/bin/aether-installer"
test -e "$root/etc/systemd/system/default.target"
test -d /usr/lib/grub
for program in mksquashfs xorriso mformat cpio gzip; do command -v "$program" >/dev/null; done
test ! -e "$out"
test ! -e "$out.partial"
mkdir -p "$stage/live" "$stage/boot/grub" "$initrd"/{bin,lib,usr,dev,proc,sys,run,newroot}
install -m755 "$base/build/prototype/target/bin/busybox" "$initrd/bin/busybox"
ln -sfn busybox "$initrd/bin/sh"
ln -sfn lib "$initrd/lib64"
ln -sfn ../lib "$initrd/usr/lib"
for library in libc.so.6 libresolv.so.2 ld-linux-x86-64.so.2; do
 install -m755 "$root/usr/lib/$library" "$initrd/lib/$library"
done
install -m755 "$base/desktop/scripts/live-init" "$initrd/init"
install -m755 "$base/desktop/scripts/live-shutdown" "$initrd/shutdown"
chroot "$initrd" /bin/busybox true
chroot "$initrd" /bin/sh -n /init
chroot "$initrd" /bin/sh -n /shutdown
(cd "$initrd" && find . -print0 | cpio --null --quiet -o --format=newc --owner=0:0 | gzip -9) >"$stage/boot/initrd.img"
release=$(cat "$base/build/desktop-kernel-stage/kernel-release")
install -m644 "$root/boot/vmlinuz-$release" "$stage/boot/vmlinuz"
printf '0.3\n' >"$stage/live/aether-release"
# Windows-style hardware database: merge hwdata + systemd's udev hwdb files
# into the binary /usr/lib/udev/hwdb.bin so udev can name devices correctly
# in the offline live image. A failure warns instead of aborting the image.
if [ -x "$root/usr/bin/systemd-hwdb" ]; then
	chroot "$root" /usr/bin/systemd-hwdb update \
		|| echo 'WARNING: systemd-hwdb update failed inside the image root; device naming may be incomplete.' >&2
fi
mksquashfs "$root" "$stage/live/rootfs.squashfs" -noappend -comp xz -Xbcj x86 -b 1M -processors "$(nproc)" -one-file-system -wildcards -e 'dev/*' 'proc/*' 'sys/*' 'run/*' 'tmp/*' 'build/*' 'sources/*' 'recipes/*'
cat >"$stage/boot/grub/grub.cfg" <<'EOF'
set default=0
set timeout=0
# Keep tty0 as the preferred kernel console when this machine has no serial
# port. With "console=ttyS0" last on a machine without ttyS0, /dev/console
# points at the missing port, writes to it fail, and LightDM never starts.
if serial --unit=0 --speed=115200; then
 terminal_input console serial
 terminal_output console serial
 set aether_console="console=tty0 console=ttyS0,115200n8"
else
 set aether_console="console=tty0"
fi
# One automatic entry: the media boots straight into the Aether desktop on a
# disposable live account, and the desktop itself offers Try Aether or Install
# Aether. There is deliberately no boot-menu choice here; hold Shift during
# firmware handoff to reach the diagnostics entries.
menuentry 'Aether Linux 0.3 Desktop' {
 linux /boot/vmlinuz $aether_console quiet loglevel=3
 initrd /boot/initrd.img
}
menuentry 'Aether live boot diagnostics' {
 linux /boot/vmlinuz $aether_console systemd.show_status=yes
 initrd /boot/initrd.img
}
if [ "$grub_platform" = efi ]; then
 menuentry 'UEFI firmware settings' { fwsetup }
fi
EOF
# Only this private mount namespace sees the native GRUB modules at their prefix.
# Host image-assembly tools do not become part of the installed operating system.
mount --bind "$root/usr/lib/grub" /usr/lib/grub
mount -o remount,bind,ro /usr/lib/grub
"$root/usr/bin/grub-mkrescue" --fonts= --themes= --locales= -o "$out.partial" "$stage" -volid AETHER_0_3
mv "$out.partial" "$out"
sha256sum "$out"
echo 'Live ISO assembled; BIOS and UEFI desktop boot verification is required before release.'
