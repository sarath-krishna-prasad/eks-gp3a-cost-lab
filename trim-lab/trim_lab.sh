#!/usr/bin/env bash
# Simulates "billed for used storage" with a sparse file behind a loop device.
# The blocks allocated in the backing file stand in for VolumeConsumedBytes on gp3a.
# It is a simulation of file system behavior, not EBS.
#
#   ./trim_lab.sh ext4
#   ./trim_lab.sh xfs
#
# Needs root for losetup, mkfs, mount and fstrim, so it calls sudo. It only touches
# /tmp/trimlab-<fs>.img and /tmp/trimlab-<fs>, and removes both when it exits.
set -euo pipefail

FS=${1:-ext4}
case "$FS" in
  ext4) MKFS_FLAGS="-E nodiscard" ;;
  xfs) MKFS_FLAGS="-K" ;;
  *) echo "usage: $0 ext4|xfs" >&2; exit 2 ;;
esac
IMG=/tmp/trimlab-$FS.img
MNT=/tmp/trimlab-$FS
LOOP=""

used() { echo "$(( $(stat -c %b "$IMG") * 512 / 1024 / 1024 )) MiB allocated in backing file"; }

cleanup() {
  sudo umount "$MNT" 2>/dev/null || true
  if [ -n "$LOOP" ]; then sudo losetup -d "$LOOP" 2>/dev/null || true; fi
  rm -f "$IMG"
}
trap cleanup EXIT

rm -f "$IMG"
truncate -s 4G "$IMG"
mkdir -p "$MNT"
LOOP=$(sudo losetup --find --show "$IMG")
echo "## fs=$FS loop=$LOOP discard_max_bytes=$(cat "/sys/block/$(basename "$LOOP")/queue/discard_max_bytes")"
# shellcheck disable=SC2086  # MKFS_FLAGS is meant to split into separate flags
sudo "/usr/sbin/mkfs.$FS" -q $MKFS_FLAGS "$LOOP" >/dev/null
echo "after mkfs (nodiscard):            $(used)"

echo "### mount with default options (what the EBS CSI driver does unless you add mountOptions)"
sudo mount "$LOOP" "$MNT"
findmnt -no OPTIONS "$MNT"
sudo dd if=/dev/urandom of="$MNT/data.bin" bs=1M count=1024 status=none
sync
echo "after writing 1 GiB:               $(used)"
sudo rm "$MNT/data.bin"
sync
sleep 2
echo "after rm + sync:                   $(used)"
sudo /usr/sbin/fstrim -v "$MNT"
sync
echo "after fstrim:                      $(used)"
sudo umount "$MNT"

echo "### mount -o discard (StorageClass mountOptions: [discard])"
sudo mount -o discard "$LOOP" "$MNT"
findmnt -no OPTIONS "$MNT"
sudo dd if=/dev/urandom of="$MNT/data.bin" bs=1M count=1024 status=none
sync
echo "after writing 1 GiB:               $(used)"
sudo rm "$MNT/data.bin"
sync
prev=0
for t in 3 10 30 60; do
  sleep $(( t - prev ))
  prev=$t
  echo "online discard, ${t}s after rm:   $(used)"
done
