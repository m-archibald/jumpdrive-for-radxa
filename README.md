# Jumpdrive for Radxa (Dual-Storage Alpine RAM Flasher)

A lightweight, rootless appliance that boots Radxa boards (Rockchip RK3566 / RK3568 / RK3588 / RK3399) into an ultra-fast RAM-resident Alpine Linux environment and exposes **BOTH** the internal eMMC and the MicroSD card simultaneously as plug-and-play USB Mass Storage drives.

Turns your Radxa board into a high-speed, dual-slot USB flasher and recovery dock for flashing operating systems (Radxa OS, Ubuntu, Armbian, DietPi) directly using desktop tools like **Raspberry Pi Imager**, **Rufus**, or **BalenaEtcher**.

---

## Key Features

1. **Dual USB Storage Drives (Both Exposed Over Single USB-C)**:
   * **LUN 0**: MicroSD Card Slot (`Radxa MicroSD Storage`, removable & hot-swappable)
   * **LUN 1**: Internal eMMC (`Radxa eMMC Storage`, fixed disk)
   * Plug the board into Windows, macOS, or Linux, and **both drives appear as separate drive letters / disks** simultaneously.
   * Flash either the internal eMMC or the MicroSD card directly with Rufus, Balena Etcher, or Raspberry Pi Imager.

2. **Dynamic Hardware SD Hotplug & Auto-Eject**:
   * Integrated background daemon (`sd-hotplug-monitor.sh`) listens to the board's physical card-detect pin.
   * **Eject**: Pulling the MicroSD card immediately triggers a SCSI `MEDIA NOT PRESENT` event to the host PC, cleanly unmounting the volume without filesystem corruption or "unsafe removal" warnings.
   * **Insert**: Inserting a card dynamically attaches it to LUN 0, tuning the block queue and alerting the host OS to mount the new card.

3. **High-Speed Streaming Engine (`nofua=1`)**:
   * Bypasses synchronous SCSI Force Unit Access (FUA) flash flush delays, eliminating write bottlenecks and unlocking full USB 2.0 streaming throughput (~35 MB/s).
   * Block layer optimizations (`read_ahead_kb=1024`, scheduler set to `none`, `stall=0`).

4. **100% RAM-Resident (Zero-Corruption Risk)**:
   * U-Boot loads the kernel, device tree, and Alpine `initramfs` entirely into memory.
   * Neither the MicroSD card nor the eMMC is mounted read-write by the running OS.
   * You can re-flash the MicroSD card while booted, overwrite the internal eMMC, or yank the power cord at any time without corrupting the running system.

5. **Zero-Driver USB Serial Console (CDC ACM)**:
   * Plug into any computer and open the native USB Serial COM port (Windows) or `/dev/ttyACM0` (Linux/macOS) at 115200 baud.
   * Managed via Busybox `getty` for line buffering and interactive root shell access.

6. **Out-of-the-Box WiFi & SSH (`radxa` / `radxa`)**:
   * Dropbear SSH server is pre-configured and active on port 22 across all network interfaces (Ethernet, WiFi, and USB Ethernet).
   * **Simple Manual WiFi**: Pop the SD card into your computer and edit `wifi.txt` on the boot partition with your network SSID & password.
   * Default credentials:
     * **User**: `radxa` | **Password**: `radxa` (with `sudo` permissions)
     * **Root**: `root` | **Password**: `radxa`

7. **USB-C Virtual Ethernet (SSH Over Single Cable)**:
   * Configures a virtual Ethernet adapter (`192.168.7.2`).
   * SSH into the board directly over the single USB-C cable without needing a router or local WiFi network.

8. **Real-Time Disk I/O & Heartbeat LED Monitor**:
   * **Rapid Strobe (60ms)**: Actively writing sectors to either storage medium.
   * **Rhythmic Pulse (150ms)**: Actively verifying / checksumming sectors.
   * **Card Eject / Insert Signals**: 2 quick blinks on card pull, 3 quick blinks on card insert.
   * **Connected & Idle**: A calm 30ms heartbeat "blip" every 2.5 seconds indicating the board is alive and standing by.

---

## Quick Start: Flash & Use

### 1. Write the Flasher Image
* Flash the compiled image (e.g. `radxa03w-flasher.img` or board image from `dist/`) to a MicroSD card using Raspberry Pi Imager, Rufus, or Etcher.

### 2. Configure WiFi (Optional)
* Right after flashing, open the FAT32 `boot` partition on your computer.
* Open `wifi.txt` in any text editor:
  ```text
  ssid=MyHomeWiFi
  psk=MySecretPassword
  ```
* Save the file and eject. When the Radxa boots, it automatically connects to your WiFi!

### 3. Connect & Flash Your OS
1. Insert the MicroSD card into your Radxa board.
2. Connect a USB-C cable from your PC to the board's **USB OTG port**.
3. In ~2 seconds, your PC will recognize two USB storage drives:
   * Drive 1: *Radxa MicroSD Storage*
   * Drive 2: *Radxa eMMC Storage*
4. Open Raspberry Pi Imager, Rufus, or BalenaEtcher on your PC.
5. Select your target operating system image (Ubuntu, Radxa OS, Armbian, etc.) and choose whether to flash the internal eMMC or the MicroSD card.
6. Watch the onboard LED:
   * Fast strobe = writing
   * Pulsing = verifying
   * Gentle blip every 2.5s = idle & ready!

### 4. Interactive Serial Shell & Diagnostics
Connect via PuTTY or terminal emulator to the USB Serial COM port (`115200` baud) or over SSH:
```bash
ssh radxa@<board-ip>
# Password: radxa
```

View system status and hardware detection anytime:
```bash
cat /var/log/jumpdrive.log
cat /proc/partitions
```

---

## Supported Boards & Hardware Testing Status

> [!NOTE]
> **Physical Hardware Testing**:
> * **Radxa Zero 3W**: **Fully tested and verified on physical hardware**. Dual USB storage exposure (eMMC + MicroSD), high-speed streaming writes, dynamic card hotplug/eject, LED activity monitors, serial console, and Wi-Fi/SSH have all been validated on device.
> * **Other boards (Zero 3E, Rock 3A, Rock 3C, Rock 4C+, Rock 5A, Rock 5B)**: Built using official Radxa vendor BSP kernels and board-specific device trees. While the architecture and gadget subsystem are identical, they have not yet been tested on physical hardware. Testing feedback is welcome — please [submit a Hardware Test Report](https://github.com/m-archibald/jumpdrive-for-radxa/issues/new?template=hardware-test-report.yml)!

| Board | SoC | Architecture | Storage Supported | Hardware Tested |
| :--- | :--- | :--- | :--- | :--- |
| **Radxa Zero 3W** | RK3566 | aarch64 | eMMC + MicroSD | **Yes (Verified on Physical Board)** |
| **Radxa Zero 3E** | RK3566 | aarch64 | eMMC + MicroSD | Untested (Shares Zero 3W SoC/Kernel) |
| **Radxa Rock 3A** | RK3568 | aarch64 | eMMC + MicroSD | Untested |
| **Radxa Rock 3C** | RK3566 | aarch64 | eMMC + MicroSD | Untested |
| **Radxa Rock 4C+** | RK3399 | aarch64 | eMMC + MicroSD | Untested |
| **Radxa Rock 5A** | RK3588S | aarch64 | eMMC + MicroSD | Untested |
| **Radxa Rock 5B** | RK3588 | aarch64 | eMMC + MicroSD | Untested |

---

## Multi-Board CLI Builder

### Prerequisites
On Debian/Ubuntu:
```bash
sudo apt-get install -y p7zip-full e2fsprogs fdisk xz-utils cpio python3-pip dosfstools
pip3 install -r requirements.txt
```

### List Supported Boards
```bash
./radxa_flasher_builder.py list
```

### Build for a Specific Board
```bash
./radxa_flasher_builder.py build radxa-zero3w
./radxa_flasher_builder.py build rock-5b
```

### Build All Boards
```bash
./radxa_flasher_builder.py build all
```

Output raw disk images are generated in the `dist/` directory.

---

## GitHub Actions CI/CD

This repository includes a GitHub Actions workflow (`.github/workflows/build-flasher-images.yml`) that automatically builds and compresses `.img.xz` flasher images for all supported Radxa boards on every push.

---

## License

MIT License. Built for the Radxa & maker community.
