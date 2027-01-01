#!/bin/bash
# Exercise the installer backend's manual partition plan against a disposable
# 20 GiB disk image. The first part keeps an existing EFI partition, reformats
# an existing root partition, deletes one partition and creates a swap
# partition in the freed space. It then checks that an invalid plan is rejected
# before the disk is changed.
set -euo pipefail
if [ "${AETHER_INSTALLER_TEST_NS:-}" != 1 ]; then
    exec unshare --mount --propagation private env AETHER_INSTALLER_TEST_NS=1 bash "$0"
fi
base=/opt/aether
root=${AETHER_TEST_ROOT:-$base/desktop-system}
work=${AETHER_TEST_WORK:-$base/build/installer-manual-test}
disk_image=$work/disk.raw
log=$base/logs/desktop/installer-manual.log
exec >"$log" 2>&1
mkdir -p "$work"
truncate -s 20G "$disk_image"
test -x "$root/usr/libexec/aether-installer-backend" || { echo 'backend missing from image'; exit 1; }
disk=$(losetup --find --show --partscan "$disk_image")
echo "scratch disk: $disk"
cleanup() {
    umount -R "$root/mnt/aether-install" 2>/dev/null || true
    umount "$root/run/initramfs/live/lower" 2>/dev/null || true
    umount "$root/sys/firmware" 2>/dev/null || true
    umount "$root/dev" 2>/dev/null || true
    umount "$root/proc" 2>/dev/null || true
    umount "$root/sys" 2>/dev/null || true
    losetup -d "$disk" 2>/dev/null || true
}
trap cleanup EXIT
mkdir -p "$root/run/initramfs/live/lower" "$root/mnt/aether-install"
mountpoint -q "$root/run/initramfs/live/lower" || mount --bind "$root" "$root/run/initramfs/live/lower"
mountpoint -q "$root/dev" || mount --bind /dev "$root/dev"
mountpoint -q "$root/proc" || mount -t proc proc "$root/proc"
mountpoint -q "$root/sys" || mount -t sysfs sysfs "$root/sys"
mountpoint -q "$root/sys/firmware" || mount -t tmpfs tmpfs "$root/sys/firmware"
mkdir -p "$root/sys/firmware/efi/efivars"
guid=8be4df61-93ca-11d2-aa0d-00e098032b8c
printf '\006\000\000\000\001' >"$root/sys/firmware/efi/efivars/SecureBoot-$guid"
printf '\006\000\000\000\000' >"$root/sys/firmware/efi/efivars/SetupMode-$guid"
openssl x509 -in "$root/usr/share/aether/secureboot/db.crt" -outform DER -out "$work/db.der"
{ printf '\006\000\000\000'; cat "$work/db.der"; } >"$root/sys/firmware/efi/efivars/db-$guid"

# Build a disk with an existing GPT layout: EFI, old root and old data.
wipefs -a "$disk" >/dev/null
printf 'label: gpt\nstart=1MiB, size=512MiB, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="Existing EFI"\nstart=513MiB, size=12GiB, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="Old Root"\nstart=12801MiB, size=256MiB, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="Old Data"\n' | sfdisk --wipe always "$disk" >/dev/null
partx -u "$disk" || true
udevadm settle || true
mkfs.fat -F32 -n OLD_EFI "${disk}p1" >/dev/null
mkfs.ext4 -q -F -L OLD_ROOT "${disk}p2"
mkfs.ext4 -q -F -L OLD_DATA "${disk}p3"
efi_uuid_before=$(blkid -s UUID -o value "${disk}p1")
root_uuid_before=$(blkid -s UUID -o value "${disk}p2")

json=$(printf '{"mode":"manual","disk":"%s","username":"aether","password":"AetherTest12345","encrypt":false,"lvm":false,"storage_password":"","recovery_password":"","backup":"","confirmation":"ERASE %s","timezone":"UTC","keyboard":"us","language":"en_US.UTF-8","manual":{"table":"keep","wipe_table":false,"existing":[{"device":"%s","action":"keep","mountpoint":"/boot/efi"},{"device":"%s","action":"format","filesystem":"ext4","mountpoint":"/"},{"device":"%s","action":"delete"}],"new":[{"role":"swap","filesystem":"swap","mountpoint":"","size_mib":256}]}}' "$disk" "$disk" "${disk}p1" "${disk}p2" "${disk}p3")
printf '%s' "$json" | chroot "$root" /usr/libexec/aether-installer-backend --graphical
echo 'manual backend completed without error'
blkid "${disk}p1" "${disk}p2" "${disk}p3"
[ "$(blkid -s UUID -o value "${disk}p1")" = "$efi_uuid_before" ] || { echo 'kept EFI partition was changed'; exit 1; }
[ "$(blkid -s TYPE -o value "${disk}p3")" = "swap" ] || { echo 'new swap partition is missing'; exit 1; }
root_uuid_after=$(blkid -s UUID -o value "${disk}p2")
[ "$root_uuid_after" != "$root_uuid_before" ] || { echo 'root partition was not reformatted'; exit 1; }
[ "$(blkid -s LABEL -o value "${disk}p2")" = "AETHER_ROOT" ] || { echo 'root label missing'; exit 1; }
[ "$(blkid -s PARTUUID -o value "${disk}p2")" = "4d930fbf-d515-4033-8860-36586b69500b" ] || { echo 'root PARTUUID is wrong'; exit 1; }
sw_uuid=$(blkid -s UUID -o value "${disk}p3")
mp=$work/inspect
mkdir -p "$mp"
mount "${disk}p2" "$mp"
cleanup_inspect() { umount "$mp" 2>/dev/null || true; }
trap 'cleanup_inspect; cleanup' EXIT
grep -q "^UUID=$root_uuid_after / ext4 " "$mp/etc/fstab" || { echo 'root fstab entry missing'; exit 1; }
grep -q "^UUID=$efi_uuid_before /boot/efi vfat " "$mp/etc/fstab" || { echo 'EFI fstab entry missing'; exit 1; }
grep -q "^UUID=$sw_uuid none swap " "$mp/etc/fstab" || { echo 'swap fstab entry missing'; exit 1; }
if grep -q " /boot " "$mp/etc/fstab"; then echo 'unexpected /boot entry'; exit 1; fi
grep -q 'chainloader /boot/efi/EFI/aether/aether.efi' "$mp/boot/grub/grub.cfg" || { echo 'UEFI fallback config missing'; exit 1; }
umount "$mp"
esp=$work/uefi-check
mkdir -p "$esp"
mount "${disk}p1" "$esp"
for file in EFI/BOOT/BOOTX64.EFI EFI/BOOT/grubx64.efi EFI/aether/aether.efi boot/grub/grub.cfg; do
    test -f "$esp/$file" || { echo "missing signed asset: $file"; exit 1; }
done
grep -q 'chainloader /EFI/aether/aether.efi' "$esp/boot/grub/grub.cfg"
cert=$root/usr/share/aether/secureboot/db.crt
sbverify --cert "$cert" "$esp/EFI/BOOT/BOOTX64.EFI" >/dev/null
sbverify --cert "$cert" "$esp/EFI/BOOT/grubx64.efi" >/dev/null
sbverify --cert "$cert" "$esp/EFI/aether/aether.efi" >/dev/null
umount "$esp"

# An invalid plan (kept root, no EFI partition) must fail before disk changes.
bad_json=$(printf '{"mode":"manual","disk":"%s","username":"aether","password":"AetherTest12345","encrypt":false,"lvm":false,"storage_password":"","recovery_password":"","backup":"","confirmation":"ERASE %s","timezone":"UTC","keyboard":"us","language":"en_US.UTF-8","manual":{"table":"keep","wipe_table":false,"existing":[{"device":"%s","action":"delete"},{"device":"%s","action":"keep","mountpoint":"/"},{"device":"%s","action":"delete"}],"new":[]}}' "$disk" "$disk" "${disk}p1" "${disk}p2" "${disk}p3")
if printf '%s' "$bad_json" | chroot "$root" /usr/libexec/aether-installer-backend --graphical; then
    echo 'invalid manual plan was accepted'; exit 1
fi
[ "$(blkid -s UUID -o value "${disk}p2")" = "$root_uuid_after" ] || { echo 'invalid plan changed the disk'; exit 1; }
echo 'INSTALLER_MANUAL_PASS'
