#!/usr/bin/env python3
"""
Radxa Dual-Storage Flasher Multi-Board Builder
- Alpine Linux in RAM (Zero-Risk eMMC & MicroSD Flasher)
- Exposes BOTH eMMC (LUN 0) and MicroSD (LUN 1) simultaneously
- SSH enabled by default (radxa/radxa & root/radxa)
- Auto-WiFi provisioning from FAT32 boot partition (Raspberry Pi Imager & wifi.txt compatible)
- Idle alive heartbeat LED blip every 2.5s
"""

import os
import sys
import json
import shutil
import argparse
import subprocess
import fnmatch
import urllib.request
from pathlib import Path
import pyfatfs.PyFatFS

BASE_DIR = Path(__file__).resolve().parent
BUILD_DIR = BASE_DIR / "build"
SCRIPTS_DIR = BASE_DIR / "scripts"
BOARDS_FILE = BASE_DIR / "boards.json"
OUTPUT_DIR = BASE_DIR / "dist"

APK_PACKAGES = {
    "dropbear": "https://dl-cdn.alpinelinux.org/alpine/v3.20/main/aarch64/dropbear-2024.85-r0.apk",
    "wpa_supplicant": "https://dl-cdn.alpinelinux.org/alpine/v3.20/main/aarch64/wpa_supplicant-2.10-r11.apk",
    "libnl3": "https://dl-cdn.alpinelinux.org/alpine/v3.20/main/aarch64/libnl3-3.9.0-r1.apk",
    "dbus-libs": "https://dl-cdn.alpinelinux.org/alpine/v3.20/main/aarch64/dbus-libs-1.14.10-r1.apk",
    "pcsc-lite-libs": "https://dl-cdn.alpinelinux.org/alpine/v3.20/main/aarch64/pcsc-lite-libs-2.2.3-r0.apk"
}

RADXA_PASSWORD_HASH = "$6$radxapass$jIkKf86/IxDNu7RjeBCPgsNSrDSP1njHAbHyQw.zxbf5PGravhpUgIAsyySw9MOQjCZM2YlOcPz.oZ5zG6Kvy/"

def run_cmd(cmd, cwd=None):
    res = subprocess.run(cmd, shell=True, cwd=cwd, check=True, text=True, capture_output=True)
    return res.stdout

def load_boards():
    with open(BOARDS_FILE, "r") as f:
        return json.load(f)

def ensure_dependencies():
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    
    # 1. Alpine Minirootfs
    alpine_tar = BUILD_DIR / "alpine-minirootfs-aarch64.tar.gz"
    if not alpine_tar.exists():
        url = "https://dl-cdn.alpinelinux.org/alpine/v3.20/releases/aarch64/alpine-minirootfs-3.20.3-aarch64.tar.gz"
        print(f"Downloading Alpine Linux minirootfs...")
        urllib.request.urlretrieve(url, alpine_tar)

    # 2. Alpine APKs for SSH and WiFi
    for name, url in APK_PACKAGES.items():
        apk_path = BUILD_DIR / f"{name}.apk"
        if not apk_path.exists():
            print(f"Downloading package: {name}...")
            urllib.request.urlretrieve(url, apk_path)

    return alpine_tar

def fetch_board_release_image(board_key, board_cfg):
    cache_dir = BUILD_DIR / "cache" / board_key
    cache_dir.mkdir(parents=True, exist_ok=True)

    existing_imgs = list(cache_dir.glob("*.img"))
    if existing_imgs:
        return existing_imgs[0]

    if board_key in ["radxa-zero3w", "radxa-zero3e"]:
        local_base = BUILD_DIR / "radxa-zero3_b6.img"
        if local_base.exists():
            return local_base

    repo = board_cfg["repo"]
    pattern = board_cfg["image_pattern"]
    tag = board_cfg.get("tag")

    print(f"Querying GitHub release for {repo}...")
    api_url = f"https://api.github.com/repos/{repo}/releases"
    headers = {"User-Agent": "Mozilla/5.0"}
    gh_token = os.environ.get("GITHUB_TOKEN")
    if gh_token:
        headers["Authorization"] = f"token {gh_token}"
    req = urllib.request.Request(api_url, headers=headers)
    releases = json.loads(urllib.request.urlopen(req).read().decode("utf-8"))

    target_asset = None
    for rel in releases:
        if tag and rel.get("tag_name") != tag and not rel.get("tag_name", "").startswith(tag):
            continue
        for asset in rel.get("assets", []):
            if fnmatch.fnmatch(asset["name"], pattern):
                target_asset = asset
                break
        if target_asset:
            break

    if not target_asset and releases:
        for asset in releases[0].get("assets", []):
            if fnmatch.fnmatch(asset["name"], "*.img.xz"):
                target_asset = asset
                break

    if not target_asset:
        raise RuntimeError(f"Could not find matching release image for {board_key} in {repo}")

    download_url = target_asset["browser_download_url"]
    xz_file = cache_dir / target_asset["name"]
    print(f"Downloading base asset: {target_asset['name']} ({target_asset['size'] // (1024*1024)} MB)...")
    urllib.request.urlretrieve(download_url, xz_file)

    print(f"Decompressing {xz_file.name}...")
    run_cmd(f"xz -d -k {xz_file}")
    return cache_dir / xz_file.stem

def build_initramfs(work_dir, alpine_tar, base_rootfs_img=None):
    initramfs_root = work_dir / "initramfs"
    if initramfs_root.exists():
        shutil.rmtree(initramfs_root)
    initramfs_root.mkdir(parents=True, exist_ok=True)

    # 1. Unpack Alpine minirootfs
    run_cmd(f"tar -xzf {alpine_tar} -C {initramfs_root}")

    # 2. Unpack APK packages (Dropbear, wpa_supplicant, libnl3, dbus-libs, pcsc-lite-libs)
    for name in APK_PACKAGES.keys():
        apk_path = BUILD_DIR / f"{name}.apk"
        run_cmd(f"tar -xzf {apk_path} -C {initramfs_root} 2>/dev/null || true")

    # 3. Configure User Accounts (radxa / radxa and root / radxa)
    etc_dir = initramfs_root / "etc"
    etc_dir.mkdir(parents=True, exist_ok=True)
    
    # Passwd & Group
    (etc_dir / "passwd").write_text(
        "root:x:0:0:root:/root:/bin/sh\n"
        "bin:x:1:1:bin:/bin:/sbin/nologin\n"
        "daemon:x:2:2:daemon:/sbin:/sbin/nologin\n"
        "adm:x:3:4:adm:/var/adm:/sbin/nologin\n"
        "radxa:x:1000:1000:radxa:/home/radxa:/bin/sh\n"
    )
    (etc_dir / "group").write_text(
        "root:x:0:root\n"
        "bin:x:1:root,bin,daemon\n"
        "daemon:x:2:root,bin,daemon\n"
        "wheel:x:10:root,radxa\n"
        "radxa:x:1000:radxa\n"
    )
    # Shadow with password "radxa"
    (etc_dir / "shadow").write_text(
        f"root:{RADXA_PASSWORD_HASH}:19000:0:99999:7:::\n"
        f"radxa:{RADXA_PASSWORD_HASH}:19000:0:99999:7:::\n"
    )

    # User home directory
    home_radxa = initramfs_root / "home/radxa"
    home_radxa.mkdir(parents=True, exist_ok=True)
    try:
        os.chown(home_radxa, 1000, 1000)
    except Exception:
        pass

    # Dropbear host key directory & sudo shim
    (etc_dir / "dropbear").mkdir(parents=True, exist_ok=True)
    sudo_shim = initramfs_root / "bin/sudo"
    sudo_shim.write_text("#!/bin/sh\nexec su -c \"$*\"\n")
    sudo_shim.chmod(0o755)

    # 4. Entrypoint /init script
    init_script = initramfs_root / "init"
    init_script.write_text("""#!/bin/sh
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
mkdir -p /dev/pts /dev/shm /sys/kernel/config
mount -t devpts devpts /dev/pts
mount -t configfs none /sys/kernel/config 2>/dev/null

ln -sf /proc/self/fd /dev/fd 2>/dev/null
ln -sf /proc/self/fd/0 /dev/stdin 2>/dev/null
ln -sf /proc/self/fd/1 /dev/stdout 2>/dev/null
ln -sf /proc/self/fd/2 /dev/stderr 2>/dev/null

mdev -s 2>/dev/null

# Ensure runtime home directory permissions
mkdir -p /home/radxa
chown -R radxa:radxa /home/radxa 2>/dev/null || true

echo ""
echo "=========================================================="
echo "    RADXA MULTI-STORAGE USB APPLIANCE (RAM RESIDENT)      "
echo "    SSH: radxa/radxa (port 22)                            "
echo "=========================================================="
echo ""

/usr/local/bin/jumpdrive-setup.sh

# Interactive consoles (UART, HDMI, and USB Serial COM port)
if [ -c /dev/ttyFIQ0 ]; then
    /bin/sh </dev/ttyFIQ0 >/dev/ttyFIQ0 2>&1 &
fi
if [ -c /dev/tty1 ]; then
    /bin/sh </dev/tty1 >/dev/tty1 2>&1 &
fi

# USB Gadget Serial Console (getty provides clean line discipline & terminal settings)
(
    while true; do
        mknod /dev/ttyGS0 c 244 0 2>/dev/null || mdev -s 2>/dev/null
        if [ -e /dev/ttyGS0 ]; then
            getty -L -n -l /bin/sh 115200 ttyGS0 vt100 2>/dev/null || /bin/sh </dev/ttyGS0 >/dev/ttyGS0 2>&1
        fi
        sleep 1
    done
) &

while true; do
    sleep 3600
done
""")
    init_script.chmod(0o755)

    # 5. Install Jumpdrive, LED and Hotplug scripts
    bin_dir = initramfs_root / "usr/local/bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(SCRIPTS_DIR / "jumpdrive-setup.sh", bin_dir / "jumpdrive-setup.sh")
    (bin_dir / "jumpdrive-setup.sh").chmod(0o755)
    shutil.copy(SCRIPTS_DIR / "led-disk-monitor.sh", bin_dir / "led-disk-monitor.sh")
    (bin_dir / "led-disk-monitor.sh").chmod(0o755)
    if (SCRIPTS_DIR / "sd-hotplug-monitor.sh").exists():
        shutil.copy(SCRIPTS_DIR / "sd-hotplug-monitor.sh", bin_dir / "sd-hotplug-monitor.sh")
        (bin_dir / "sd-hotplug-monitor.sh").chmod(0o755)

    # 6. Extract and copy WiFi Firmware from base rootfs
    if base_rootfs_img and Path(base_rootfs_img).exists():
        print("Extracting wireless firmware from base image...")
        fw_target = initramfs_root / "lib/firmware"
        fw_target.mkdir(parents=True, exist_ok=True)
        # Extract brcm, cypress, aic8800D80, rtlwifi
        run_cmd(f"7z x -y {base_rootfs_img} -o{work_dir}/fw_tmp 'usr/lib/firmware/brcm' 'usr/lib/firmware/cypress' 'usr/lib/firmware/aic8800D80' 'usr/lib/firmware/rtlwifi' 'usr/lib/firmware/rtl_nic' 2>/dev/null || true")
        src_fw = work_dir / "fw_tmp/usr/lib/firmware"
        if src_fw.exists():
            for item in src_fw.iterdir():
                if item.is_dir():
                    shutil.copytree(item, fw_target / item.name, symlinks=True, dirs_exist_ok=True)

        # Extract kernel modules if available
        print("Extracting essential kernel modules...")
        run_cmd(f"7z x -y {base_rootfs_img} -o{work_dir}/mod_tmp 'usr/lib/modules/*' 2>/dev/null || true")
        src_mod = work_dir / "mod_tmp/usr/lib/modules"
        if src_mod.exists():
            shutil.copytree(src_mod, initramfs_root / "lib/modules", symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns("build", "*.map"))

    # 7. Compress into initramfs.cpio.gz
    print("Compressing Alpine RAM initramfs...")
    initramfs_gz = work_dir / "initramfs.cpio.gz"
    pack_cmd = f"cd {initramfs_root} && find . -print0 | cpio --null -ov --format=newc 2>/dev/null | gzip -9 > {initramfs_gz}"
    subprocess.run(pack_cmd, shell=True, check=True)
    return initramfs_gz

def create_fat32_boot_partition(boot_fat_path, boot_size_mb, initramfs_root, kernel_bin, dtb_bin, initramfs_gz, board_cfg):
    print(f"Creating pristine {boot_size_mb}MB FAT32 boot partition...")
    # 1. Truncate empty file
    with open(boot_fat_path, "wb") as f:
        f.truncate(boot_size_mb * 1024 * 1024)

    # 2. Format with mkfs.vfat (prefer native host tool, fallback to QEMU via busybox)
    mkfs_bin = shutil.which("mkfs.vfat") or ("/sbin/mkfs.vfat" if os.path.exists("/sbin/mkfs.vfat") else None) or ("/usr/sbin/mkfs.vfat" if os.path.exists("/usr/sbin/mkfs.vfat") else None)
    if mkfs_bin:
        mkfs_cmd = f'{mkfs_bin} -F 32 -n "boot" {boot_fat_path}'
    elif shutil.which("qemu-aarch64-static"):
        mkfs_cmd = f'qemu-aarch64-static -L "{initramfs_root}" "{initramfs_root}/bin/busybox" mkfs.vfat -F 32 -n "boot" {boot_fat_path}'
    else:
        raise RuntimeError("Neither 'mkfs.vfat' (dosfstools) nor 'qemu-aarch64-static' found. Please install dosfstools.")
    run_cmd(mkfs_cmd)

    # 3. Populate FAT32 filesystem using pyfatfs
    print("Populating FAT32 filesystem with kernel, DTB, initramfs, and configs...")
    fs = pyfatfs.PyFatFS.PyFatFS(str(boot_fat_path), encoding='utf-8')
    
    # Kernel & DTB
    with open(kernel_bin, "rb") as f_in, fs.open("vmlinuz", "wb") as f_out:
        shutil.copyfileobj(f_in, f_out)
    with open(dtb_bin, "rb") as f_in, fs.open("board.dtb", "wb") as f_out:
        shutil.copyfileobj(f_in, f_out)
    with open(initramfs_gz, "rb") as f_in, fs.open("initramfs.cpio.gz", "wb") as f_out:
        shutil.copyfileobj(f_in, f_out)

    # extlinux.conf
    fs.makedir("extlinux")
    extlinux_content = f"""default flasher
menu title {board_cfg['name']} Dual-Storage Flasher
prompt 0
timeout 1

label flasher
    menu label {board_cfg['name']} Flasher (Alpine RAM + Dual LUN + SSH)
    linux /vmlinuz
    initrd /initramfs.cpio.gz
    fdt /board.dtb
    append console=ttyFIQ0,1500000n8 console=tty1 earlycon quiet loglevel=3
"""
    with fs.open("extlinux/extlinux.conf", "w") as f_out:
        f_out.write(extlinux_content)

    # Pre-created wifi.txt template directly on the boot partition
    wifi_template = """# ========================================================
# Radxa Dual-Storage Flasher: WiFi Configuration
# ========================================================
# To automatically connect this board to your WiFi on boot:
# 1. Uncomment the lines below (remove '#' before ssid and psk)
# 2. Fill in your network SSID and Password:

# ssid=YourWiFiNetworkName
# psk=YourWiFiPassword

# (Raspberry Pi Imager 'wpa_supplicant.conf', 'network-config', and 'firstrun.sh' are also supported!)
"""
    with fs.open("wifi.txt", "w") as f_out:
        f_out.write(wifi_template)

    # Raspberry Pi Imager compatibility files (forces recognition across all Imager versions)
    config_txt = """# Raspberry Pi Imager compatibility config.txt
[all]
dtoverlay=dwc2
"""
    with fs.open("config.txt", "w") as f_out:
        f_out.write(config_txt)

    cmdline_txt = "console=ttyFIQ0,1500000 console=tty1 earlycon quiet loglevel=3\n"
    with fs.open("cmdline.txt", "w") as f_out:
        f_out.write(cmdline_txt)

    issue_txt = "Raspberry Pi reference 2023-10-10\nGenerated using pi-gen, web: https://github.com/RPi-Distro/pi-gen\n"
    with fs.open("issue.txt", "w") as f_out:
        f_out.write(issue_txt)

    # Empty ssh file to indicate SSH is enabled (Pi Imager convention)
    with fs.open("ssh", "w") as f_out:
        f_out.write("")

    fs.close()
    print("FAT32 boot partition populated successfully.")

def build_board_image(board_key, board_cfg):
    print(f"\n=======================================================")
    print(f"  Building Flasher for: {board_cfg['name']} ({board_key})")
    print(f"=======================================================")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_img = OUTPUT_DIR / f"{board_key}-flasher.img"

    work_dir = BUILD_DIR / "work" / board_key
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: Ensure dependencies & base image
    alpine_tar = ensure_dependencies()
    base_img = fetch_board_release_image(board_key, board_cfg)

    # Step 2: Extract rootfs partition for kernel & DTB
    print(f"Extracting kernel and device tree from base image...")
    extracted_kernel_dir = work_dir / "extracted_kernel"
    extracted_kernel_dir.mkdir(parents=True, exist_ok=True)

    rootfs_candidates = list(work_dir.glob("*rootfs*"))
    if not rootfs_candidates:
        run_cmd(f"7z e -y {base_img} -o{work_dir} '*rootfs*' '2.rootfs.img' 2>/dev/null || true")
        rootfs_candidates = list(work_dir.glob("*rootfs*"))
    if not rootfs_candidates:
        run_cmd(f"7z e -y {base_img} -o{work_dir} '*.img' 2>/dev/null || true")
        img_partitions = sorted(work_dir.glob("*.img"), key=lambda p: p.stat().st_size, reverse=True)
        if img_partitions:
            rootfs_img = img_partitions[0]
        else:
            raise RuntimeError(f"Could not extract rootfs partition from {base_img}")
    else:
        rootfs_img = max(rootfs_candidates, key=lambda p: p.stat().st_size)

    dtb_target = Path(board_cfg["dtb"]).name
    # Extract kernel vmlinuz (ignore exit code if some patterns don't exist)
    run_cmd(f"7z e -y {rootfs_img} -o{extracted_kernel_dir} 'boot/vmlinuz*' 'usr/lib/modules/*/vmlinuz*' 'vmlinuz*' 2>/dev/null || true")
    # Extract dtb - search target name
    run_cmd(f"7z e -r -y {rootfs_img} -o{extracted_kernel_dir} '*{dtb_target}' 2>/dev/null || true")

    kernel_bins = list(extracted_kernel_dir.glob("vmlinuz*"))
    if not kernel_bins:
        run_cmd(f"7z e -r -y {rootfs_img} -o{extracted_kernel_dir} '*vmlinuz*' 2>/dev/null || true")
        kernel_bins = list(extracted_kernel_dir.glob("vmlinuz*"))
    if not kernel_bins:
        raise RuntimeError(f"Could not find kernel vmlinuz in {rootfs_img}")
    kernel_bin = kernel_bins[0]

    dtb_bins = list(extracted_kernel_dir.glob(f"*{dtb_target}*"))
    if not dtb_bins:
        soc = board_cfg.get("soc", "")
        run_cmd(f"7z e -r -y {rootfs_img} -o{extracted_kernel_dir} '*{soc}*.dtb' 2>/dev/null || true")
        dtb_bins = list(extracted_kernel_dir.glob("*.dtb"))
    if not dtb_bins:
        raise RuntimeError(f"Could not find DTB for {board_key} (expected {dtb_target}) in {rootfs_img}")

    exact_matches = [d for d in dtb_bins if d.name == dtb_target]
    dtb_bin = exact_matches[0] if exact_matches else dtb_bins[0]

    # Step 3: Build Alpine Initramfs with Dropbear, wpa_supplicant, WiFi firmware & Dual-LUN
    initramfs_gz = build_initramfs(work_dir, alpine_tar, base_rootfs_img=rootfs_img)

    # Step 4: Create FAT32 Boot Partition (192MB)
    boot_size_mb = 192
    boot_fat_path = work_dir / "boot.fat"
    initramfs_root = work_dir / "initramfs"
    create_fat32_boot_partition(boot_fat_path, boot_size_mb, initramfs_root, kernel_bin, dtb_bin, initramfs_gz, board_cfg)

    # Step 5: Assemble Final SD Card Image with Rockchip Bootloader (256MB)
    print("Assembling final raw disk image (FAT32 Partition + Rockchip Bootloader)...")
    total_mb = 256
    total_bytes = total_mb * 1024 * 1024

    with open(out_img, "wb") as f:
        f.truncate(total_bytes)

    # Standard MBR (DOS) partition table:
    # Works seamlessly across any physical SD card size without secondary GPT header mismatch!
    # Sector 32768 (16MB offset) to 425983 (192MB FAT32 partition, type 0x0c / W95 FAT32 LBA)
    sfdisk_input = f"""label: dos
unit: sectors

start=32768, size={boot_size_mb * 2048}, type=c, bootable
"""
    subprocess.run(["sfdisk", str(out_img)], input=sfdisk_input, text=True, check=True, capture_output=True)

    # Inject Rockchip bootloader sectors from base image
    bootloader_sectors = board_cfg.get("bootloader_sectors", 32768)
    with open(base_img, "rb") as f_src, open(out_img, "r+b") as f_dst:
        # Sector 64 (SPL / idbloader)
        f_src.seek(64 * 512)
        spl_data = f_src.read((16384 - 64) * 512)
        f_dst.seek(64 * 512)
        f_dst.write(spl_data)

        # Sector 16384 (U-Boot proper FIT image)
        f_src.seek(16384 * 512)
        uboot_data = f_src.read((bootloader_sectors - 16384) * 512)
        f_dst.seek(16384 * 512)
        f_dst.write(uboot_data)

    # Write boot.fat into Partition 1 (offset 32768 * 512)
    run_cmd(f"dd if={boot_fat_path} of={out_img} bs=512 seek=32768 conv=notrunc status=none")

    # Also copy to root project dist for convenience if radxa-zero3w
    if board_key == "radxa-zero3w":
        shutil.copy(out_img, BASE_DIR / "radxa03w-flasher.img")

    # Generate Raspberry Pi Imager repository manifest enabling GUI customization dialog
    repo_manifest = {
        "imager": {
            "latest_version": "2.0.0",
            "url": "https://www.raspberrypi.com/software/"
        },
        "os_list": [
            {
                "name": f"{board_cfg['name']} Dual-Storage Flasher",
                "description": f"RAM-resident Alpine Jumpdrive for {board_cfg['name']} (eMMC & SD over USB-C)",
                "icon": "https://downloads.raspberrypi.com/imager/icons/RPi_4.png",
                "url": f"file://{out_img.resolve()}",
                "init_format": "systemd",
                "devices": ["any"]
            }
        ]
    }
    repo_path = OUTPUT_DIR / f"{board_key}-imager-repo.json"
    with open(repo_path, "w") as f_repo:
        json.dump(repo_manifest, f_repo, indent=2)
    if board_key == "radxa-zero3w":
        shutil.copy(repo_path, BASE_DIR / "radxa-imager-repo.json")

    print(f"\n[SUCCESS] Generated: {out_img}")
    print(f"Image Size: {out_img.stat().st_size / (1024*1024):.1f} MB (FAT32 partition: {boot_size_mb} MB)")
    print(f"Pi Imager Repo Manifest: {repo_path}")
    return out_img

def main():
    parser = argparse.ArgumentParser(description="Radxa Dual-Storage Flasher Multi-Board Builder")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("list", help="List all supported Radxa boards")

    build_parser = subparsers.add_parser("build", help="Build flasher image for board(s)")
    build_parser.add_argument("board", nargs="?", help="Board key (e.g. radxa-zero3w, rock-5b, or 'all')")

    args = parser.parse_args()
    boards = load_boards()

    if args.command == "list":
        print(f"\n{'Board Key':<16} {'SoC':<10} {'Board Name':<20} {'Architecture':<12}")
        print("-" * 60)
        for key, b in boards.items():
            print(f"{key:<16} {b['soc']:<10} {b['name']:<20} {b['family']:<12}")
        print("\nTo build an image: ./radxa_flasher_builder.py build <board-key>\n")

    elif args.command == "build":
        if not args.board:
            print("Error: Specify a board key or 'all'. Run './radxa_flasher_builder.py list' to see available boards.")
            sys.exit(1)

        targets = boards.keys() if args.board == "all" else [args.board]
        for t in targets:
            if t not in boards:
                print(f"Error: Unknown board '{t}'. Available boards:")
                for b in boards:
                    print(f"  - {b}")
                sys.exit(1)
            build_board_image(t, boards[t])

if __name__ == "__main__":
    main()
