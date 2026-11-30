#!/bin/bash -e
# Homeframe's stage starts from stage2's root: Raspberry Pi OS Lite.
if [ ! -d "${ROOTFS_DIR}" ]; then
	copy_previous
fi
