#!/usr/bin/env python3
"""
Build a minimal, fast-booting Alpine-based eMMC Flasher image for Radxa Zero 3W (RK3566).
Zero-root required; runs entirely with user-space tools.
"""

import os
import sys
import shutil
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BUILD_DIR = BASE_DIR / "build"
SCRIPTS_DIR = BASE_DIR / "scripts"
OUTPUT_IMG = BASE_DIR / "radxa03w-flasher.img"

def run_cmd(cmd, cwd=None):
    print(f"--> Running: {cmd}")
    res = subprocess.run(cmd, shell=True, cwd=cwd, check=True, text=True, capture_output=True)
    return res.stdout

def main():
    print("=== Building Radxa Zero 3W Alpine eMMC Flasher Image ===")
    
    work_dir = BUILD_DIR / "work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    initramfs_root = work_dir / "initramfs"
    initramfs_root.mkdir(parents=True, exist_ok=True)

    # 1. Unpack Alpine minirootfs into initramfs
    print("[1/5] Extracting Alpine Linux aarch64 minirootfs...")
    alpine_tar = BUILD_DIR / "alpine-minirootfs-aarch64.tar.gz"
    run_cmd(f"tar -xzf {alpine_tar} -C {initramfs_root}")

    # 2. Add custom /init entrypoint
    print("[2/5] Installing /init, jumpdrive gadget, and LED monitor...")
    init_script = initramfs_root / "init"
    init_content = """#!/bin/sh
# Minimal fast-boot init for Radxa Zero 3W Flasher

# Mount standard virtual filesystems
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
mkdir -p /dev/pts /dev/shm /sys/kernel/config
mount -t devpts devpts /dev/pts
mount -t configfs none /sys/kernel/config 2>/dev/null

# Populate device nodes
mdev -s 2>/dev/null

echo ""
echo "=========================================================="
echo "   RADXA ZERO 3W - USB MASS STORAGE FLASHER APPLIANCE     "
echo "=========================================================="
echo ""

# Launch the USB gadget setup script
/usr/local/bin/jumpdrive-setup.sh

# Spawn interactive shell on serial console and HDMI console for debugging
if [ -c /dev/ttyFIQ0 ]; then
    /bin/sh </dev/ttyFIQ0 >/dev/ttyFIQ0 2>&1 &
fi
if [ -c /dev/tty1 ]; then
    /bin/sh </dev/tty1 >/dev/tty1 2>&1 &
fi

# Keep init alive
while true; do
    sleep 3600
done
"""
    init_script.write_text(init_content)
    init_script.chmod(0o755)

    # Copy scripts
    bin_dir = initramfs_root / "usr/local/bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    
    shutil.copy(SCRIPTS_DIR / "jumpdrive-setup.sh", bin_dir / "jumpdrive-setup.sh")
    (bin_dir / "jumpdrive-setup.sh").chmod(0o755)

    shutil.copy(SCRIPTS_DIR / "led-disk-monitor.sh", bin_dir / "led-disk-monitor.sh")
    (bin_dir / "led-disk-monitor.sh").chmod(0o755)

    # Copy essential kernel modules (if any)
    modules_src = BUILD_DIR / "extracted_modules/usr/lib/modules/5.10.160-26-rk356x"
    if modules_src.exists():
        modules_dst = initramfs_root / "lib/modules/5.10.160-26-rk356x"
        modules_dst.parent.mkdir(parents=True, exist_ok=True)
        print("Copying kernel modules into initramfs...")
        shutil.copytree(modules_src, modules_dst, symlinks=True, ignore=shutil.ignore_patterns("build", "*.map"))

    # 3. Pack initramfs
    print("[3/5] Compressing initramfs.cpio.gz...")
    initramfs_gz = work_dir / "initramfs.cpio.gz"
    pack_cmd = f"cd {initramfs_root} && find . -print0 | cpio --null -ov --format=newc | gzip -9 > {initramfs_gz}"
    subprocess.run(pack_cmd, shell=True, check=True)

    # 4. Prepare boot filesystem tree
    print("[4/5] Preparing boot filesystem (extlinux, kernel, dtb)...")
    boot_root = work_dir / "boot_fs"
    boot_root.mkdir(parents=True, exist_ok=True)

    # Copy kernel & DTB
    kernel_src = BUILD_DIR / "extracted_kernel/vmlinuz-5.10.160-26-rk356x"
    dtb_src = BUILD_DIR / "extracted_kernel/rk3566-radxa-zero3.dtb"
    
    shutil.copy(kernel_src, boot_root / "vmlinuz")
    shutil.copy(dtb_src, boot_root / "rk3566-radxa-zero3.dtb")
    shutil.copy(initramfs_gz, boot_root / "initramfs.cpio.gz")

    # Extlinux configuration
    extlinux_dir = boot_root / "extlinux"
    extlinux_dir.mkdir(parents=True, exist_ok=True)
    extlinux_conf = extlinux_dir / "extlinux.conf"
    extlinux_conf.write_text("""default flasher
menu title Radxa Zero 3W eMMC Flasher
prompt 0
timeout 1

label flasher
    menu label Radxa Zero 3W USB Mass Storage Flasher (Alpine Linux)
    linux /vmlinuz
    initrd /initramfs.cpio.gz
    fdt /rk3566-radxa-zero3.dtb
    append console=ttyFIQ0,1500000n8 console=tty1 earlycon quiet loglevel=3
""")

    # Create boot partition ext4 filesystem image using mke2fs -d (unprivileged)
    boot_img = work_dir / "boot.ext4"
    boot_size_mb = 96
    print(f"Creating {boot_size_mb}MB boot partition image with mke2fs...")
    # With -b 4096, block count is (size_in_mb * 1024 * 1024) / 4096
    blocks = (boot_size_mb * 1024 * 1024) // 4096
    mke2fs_cmd = f"mke2fs -L 'boot' -N 0 -O ^64bit -d {boot_root} -m 0 -t ext4 -b 4096 {boot_img} {blocks}"
    run_cmd(mke2fs_cmd)

    # 5. Assemble final SD card image
    print("[5/5] Assembling final SD card image with Rockchip bootloader...")
    # 16MB bootloader + 96MB boot partition + 16MB spare = 128MB total
    total_mb = 128
    total_bytes = total_mb * 1024 * 1024
    
    # 1. Create clean empty image
    with open(OUTPUT_IMG, "wb") as f:
        f.truncate(total_bytes)

    # 2. Write pristine GPT partition table
    # Sector 32768 to 229375 (96MB)
    sfdisk_input = f"""label: gpt
first-lba: 32768
unit: sectors

start=32768, size={boot_size_mb * 2048}, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="boot", bootable
"""
    sfdisk_proc = subprocess.run(["sfdisk", str(OUTPUT_IMG)], input=sfdisk_input, text=True, capture_output=True)
    if sfdisk_proc.returncode != 0:
        print(f"sfdisk stderr: {sfdisk_proc.stderr}")
        raise RuntimeError("sfdisk failed to partition image")

    # 3. Inject Rockchip bootloader components from base image
    radxa_base_img = BUILD_DIR / "radxa-zero3_b6.img"
    with open(radxa_base_img, "rb") as f_src, open(OUTPUT_IMG, "r+b") as f_dst:
        # Sector 64 (idbloader)
        f_src.seek(64 * 512)
        idbloader_data = f_src.read((16384 - 64) * 512)
        f_dst.seek(64 * 512)
        f_dst.write(idbloader_data)

        # Sector 16384 (u-boot.itb)
        f_src.seek(16384 * 512)
        uboot_data = f_src.read((32768 - 16384) * 512)
        f_dst.seek(16384 * 512)
        f_dst.write(uboot_data)

    # 4. Write boot.ext4 into Partition 1 (offset 32768 * 512)
    run_cmd(f"dd if={boot_img} of={OUTPUT_IMG} bs=512 seek=32768 conv=notrunc status=none")

    print(f"SUCCESS! Output image created at: {OUTPUT_IMG}")
    print(f"Image size: {OUTPUT_IMG.stat().st_size / (1024*1024):.1f} MB")

if __name__ == "__main__":
    main()
