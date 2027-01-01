#!/bin/bash
# Rebuild the x86_64 live ISO from the apt-root chroot.
#
# apt-root is the Aether desktop rootfs (plasmashell, Plasma Discover) plus the
# package-manager chain built in it. The existing desktop ISO already contains
# the GRUB/EFI boot machinery and an initrd whose live-init locates
# /live/rootfs.squashfs and /live/aether-release == "0.3"; so we extract that
# ISO, replace rootfs.squashfs with one built from apt-root, and reassemble.
#
# Excluded from the squashfs: the mounted pseudo-filesystems, build scratch
# (src/, tmp/) and the 2 GiB rootfs /swapfile which must never ship.
#
# Output: $BASE/images/aether-0.3-x86_64.iso
# Result on the 0.3 tree: 1,358,888,960 bytes, 422 packages, no proof stubs.
set -euo pipefail
if [ "${AETHER_ISO_NS:-}" != 1 ]; then
 exec unshare --mount --propagation private env AETHER_ISO_NS=1 bash "$0" "$@"
fi

BASE=/opt/aether
ROOT=$BASE/build/apt-root
OLD=$BASE/images/aether-0.3-x86_64-desktop.iso
STAGE=$BASE/build/unified-iso
OUT=$BASE/images/aether-0.3-x86_64.iso
LOG=$BASE/logs/apt/120-unified-iso.log
# The package-manager image also contains the updater. It must not bypass the
# ownership gate just because the unified image runs the same check later.
MIGRATION_CHECK=${AETHER_MIGRATION_CHECK:-$BASE/project/src/updates/package_migration.py}
MIGRATION_MANIFEST=${AETHER_OWNERSHIP_MANIFEST:-}
GENERATED_RULES=${AETHER_GENERATED_RULES:-$BASE/project/build/apt/package-rules.json}

mkdir -p "$(dirname "$LOG")"
exec >"$LOG" 2>&1
echo "=== x86_64 ISO with the package manager ==="
echo "START $(date -u +%FT%TZ)"

test -x "$ROOT/usr/bin/plasmashell"      || { echo "missing plasmashell"; exit 1; }
test -x "$ROOT/usr/bin/plasma-discover"  || { echo "missing plasma-discover"; exit 1; }
test -f "$ROOT/var/lib/dpkg/status"      || { echo "missing synthetic dpkg status"; exit 1; }
test -f "$OLD"                           || { echo "missing source desktop ISO"; exit 1; }

df -h / | sed 's/^/  /'
echo "apt-root size: $(du -sh "$ROOT" | cut -f1)"

echo
echo "--- preparing stage from $OLD ---"
rm -rf "$STAGE"
mkdir -p "$STAGE"
xorriso -osirrox on -indev "$OLD" -extract / "$STAGE" 2>/dev/null
test -f "$STAGE/boot/vmlinuz"
test -f "$STAGE/boot/initrd.img"
test -f "$STAGE/boot/grub/grub.cfg"
test -f "$STAGE/live/aether-release"
cat "$STAGE/live/aether-release"
# The desktop ISO's grub.cfg puts console=ttyS0 last on the kernel command
# line. On a machine with no serial port (for example a VMware VM without an
# added serial port), /dev/console then points at a device that does not
# exist; LightDM's pre-start write to it fails and the live image stops at a
# text login. Rewrite the live entry so tty0 stays the preferred console when
# GRUB finds no serial port, while a machine with a serial port keeps it.
cat >"$STAGE/boot/grub/grub.cfg" <<'EOF'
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
# drop the old rootfs so two copies never coexist on disk
rm -f "$STAGE/live/rootfs.squashfs"
echo "stage ready; free space:"
df -h / | sed 's/^/  /'

echo
echo "--- package ownership migration gate ---"
if [ -z "$MIGRATION_MANIFEST" ]; then
  echo "  AETHER_OWNERSHIP_MANIFEST is required for an update-enabled image"; exit 1
fi
if [ ! -f "$MIGRATION_CHECK" ]; then
  echo "  migration checker not found: $MIGRATION_CHECK"; exit 1
fi
GATE_ARGS=(check --root "$ROOT" --manifest "$MIGRATION_MANIFEST"
  --output "$BASE/logs/apt/migration-check.json")
if [ -f "$GENERATED_RULES" ]; then GATE_ARGS+=(--generated "$GENERATED_RULES"); fi
python3 "$MIGRATION_CHECK" "${GATE_ARGS[@]}" \
  || { echo "  package ownership/dependency migration is not ready"; exit 1; }

echo
echo "--- building rootfs.squashfs from apt-root ---"
time mksquashfs "$ROOT" "$STAGE/live/rootfs.squashfs" \
  -noappend -comp xz -Xbcj x86 -b 1M -processors "$(nproc)" -one-file-system -wildcards \
  -e 'dev/*' 'proc/*' 'sys/*' 'run/*' 'tmp/*' \
     'swapfile' 'src/*' 'build/*' 'sources/*' 'recipes/*' 'lost+found'
ls -l "$STAGE/live/rootfs.squashfs"

echo
echo "--- assembling ISO ---"
# Use the image's own GRUB modules and grub-mkrescue so the ISO has both BIOS
# and UEFI El Torito boot images. The host may only have i386-pc modules.
# Only this private mount namespace sees the image modules at their prefix.
mount --bind "$ROOT/usr/lib/grub" /usr/lib/grub
mount -o remount,bind,ro /usr/lib/grub
rm -f "$OUT" "$OUT.partial"
"$ROOT/usr/bin/grub-mkrescue" --fonts= --themes= --locales= -o "$OUT.partial" "$STAGE" -volid AETHER_0_3
mv "$OUT.partial" "$OUT"
echo "sha256:"
sha256sum "$OUT"
ls -l "$OUT"
echo "DONE $(date -u +%FT%TZ)"
