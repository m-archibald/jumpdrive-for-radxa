#!/bin/sh
# /usr/local/bin/jumpdrive-setup.sh
# Ultra-Fast Radxa Multi-Storage Gadget, Network, Serial COM & SSH Setup

LOG_FILE="/var/log/jumpdrive.log"
mkdir -p /var/log /mnt/boot

log() {
    echo "$@"
    echo "$@" >> "$LOG_FILE" 2>/dev/null
}

log "=========================================================="
log "    Radxa Jumpdrive Appliance (RAM-Resident) Booting      "
log "=========================================================="

# 1. Essential Virtual Filesystems
[ -d /proc/1 ] || mount -t proc proc /proc
[ -d /sys/kernel ] || mount -t sysfs sysfs /sys
[ -d /dev/pts ] || mount -t devtmpfs devtmpfs /dev
[ -d /sys/kernel/config ] || mount -t configfs none /sys/kernel/config 2>/dev/null
[ -e /dev/fd ] || ln -sf /proc/self/fd /dev/fd
ifconfig lo 127.0.0.1 up 2>/dev/null

# 2. Fast-load Storage & USB Gadget Kernel Modules (< 200ms)
log "Loading storage controller & USB gadget drivers..."
modprobe sdhci-of-dwcmshc 2>/dev/null || true
modprobe sdhci-of-arasan 2>/dev/null || true
modprobe sdhci-pltfm 2>/dev/null || true
modprobe sdhci 2>/dev/null || true
modprobe dw_mmc 2>/dev/null || true
modprobe dw_mmc-rockchip 2>/dev/null || true
modprobe nvme 2>/dev/null || true

modprobe libcomposite 2>/dev/null || true
modprobe usb_f_mass_storage 2>/dev/null || true
modprobe usb_f_acm 2>/dev/null || true
modprobe u_serial 2>/dev/null || true
modprobe u_ether 2>/dev/null || true
modprobe usb_f_ecm 2>/dev/null || true

mdev -s 2>/dev/null

# 3. Fast Storage Device Detection (< 1.5 seconds)
log "Detecting storage devices..."
EMMC_DEV=""
SD_DEV=""
NVME_DEV=""

for i in $(seq 1 12); do
    mdev -s 2>/dev/null
    for dev in /sys/block/mmcblk*; do
        [ -e "$dev" ] || continue
        name=$(basename "$dev")
        case "$name" in *p[0-9]*|*boot[0-9]*|*rpmb*) continue ;; esac

        devtype=$(cat "$dev/device/type" 2>/dev/null)
        if [ "$devtype" = "MMC" ] || [ -e "/dev/${name}boot0" ] || [ -d "/sys/block/$name/${name}boot0" ]; then
            [ -z "$EMMC_DEV" ] && EMMC_DEV="/dev/$name"
        elif [ "$devtype" = "SD" ]; then
            [ -z "$SD_DEV" ] && SD_DEV="/dev/$name"
        fi
    done
    if [ -n "$EMMC_DEV" ] && [ -n "$SD_DEV" ]; then
        log "Found both eMMC ($EMMC_DEV) and SD card ($SD_DEV) in $(( i * 150 ))ms."
        break
    fi
    usleep 150000
done

# Fallback: if an mmcblk device wasn't categorized yet
for dev in /sys/block/mmcblk*; do
    [ -e "$dev" ] || continue
    name=$(basename "$dev")
    case "$name" in *p[0-9]*|*boot[0-9]*|*rpmb*) continue ;; esac
    node="/dev/$name"
    if [ "$node" != "$EMMC_DEV" ] && [ "$node" != "$SD_DEV" ]; then
        if [ -z "$EMMC_DEV" ]; then
            EMMC_DEV="$node"
        elif [ -z "$SD_DEV" ]; then
            SD_DEV="$node"
        fi
    fi
done

for dev in /sys/block/nvme*n1; do
    if [ -e "$dev" ]; then
        NVME_DEV="/dev/$(basename "$dev")"
        break
    fi
done

log "Detected Storage:"
log "  Internal eMMC : ${EMMC_DEV:-"Not Detected"}"
log "  MicroSD Card  : ${SD_DEV:-"Not Detected"}"
log "  NVMe SSD      : ${NVME_DEV:-"Not Detected"}"

# 4. INSTANT CONFIGFS USB GADGET (Mass Storage + USB Serial COM + Network)
GADGET_DIR="/sys/kernel/config/usb_gadget/flasher"
if [ -d /sys/kernel/config/usb_gadget ]; then
    mkdir -p "$GADGET_DIR"
    cd "$GADGET_DIR" || exit 1

    echo 0x1d6b > idVendor      # Linux Foundation
    echo 0x0104 > idProduct     # Multifunction Composite Gadget
    echo 0x0200 > bcdUSB
    echo 0x0100 > bcdDevice

    mkdir -p strings/0x409
    echo "Radxa" > strings/0x409/manufacturer
    echo "Radxa Dual Storage Flasher" > strings/0x409/product
    echo "012345678905" > strings/0x409/serialnumber

    # MULTI-LUN MASS STORAGE GADGET
    # LUN 0: MicroSD Card Reader Slot (removable=1 for dynamic hardware hot-unplug & insert)
    # LUN 1: Internal eMMC (removable=0 Fixed Disk for permanent storage)
    mkdir -p functions/mass_storage.usb0
    echo 0 > functions/mass_storage.usb0/stall

    # LUN 0: MicroSD Card Slot (Always mapped to Slot 0, removable & hot-swappable)
    log "Configuring LUN 0: MicroSD Card Slot (Hot-swappable)"
    mkdir -p functions/mass_storage.usb0/lun.0
    echo 1 > functions/mass_storage.usb0/lun.0/removable
    echo 0 > functions/mass_storage.usb0/lun.0/ro
    echo 0 > functions/mass_storage.usb0/lun.0/cdrom
    echo 1 > functions/mass_storage.usb0/lun.0/nofua 2>/dev/null || true
    echo "Radxa   MicroSD Storage 1.00" > functions/mass_storage.usb0/lun.0/inquiry_string 2>/dev/null || true
    if [ -n "$SD_DEV" ]; then
        log "  Attached: $SD_DEV -> LUN 0"
        echo "$SD_DEV" > functions/mass_storage.usb0/lun.0/file
    else
        log "  MicroSD slot is currently empty -> LUN 0 waiting for card insert"
        echo "" > functions/mass_storage.usb0/lun.0/file 2>/dev/null || true
    fi

    # LUN 1: Internal eMMC Storage (Always mapped to Slot 1, Fixed Disk)
    if [ -n "$EMMC_DEV" ]; then
        log "Configuring LUN 1: $EMMC_DEV (eMMC Fixed Storage)"
        mkdir -p functions/mass_storage.usb0/lun.1
        echo 0 > functions/mass_storage.usb0/lun.1/removable
        echo 0 > functions/mass_storage.usb0/lun.1/ro
        echo 0 > functions/mass_storage.usb0/lun.1/cdrom
        echo 1 > functions/mass_storage.usb0/lun.1/nofua 2>/dev/null || true
        echo "$EMMC_DEV" > functions/mass_storage.usb0/lun.1/file
        echo "Radxa   eMMC Storage    1.00" > functions/mass_storage.usb0/lun.1/inquiry_string 2>/dev/null || true
    fi

    # Optimize MMC Block Queues for maximum sequential streaming throughput
    for dev in "$SD_DEV" "$EMMC_DEV"; do
        [ -n "$dev" ] || continue
        bname=$(basename "$dev")
        [ -e "/sys/block/$bname/queue/read_ahead_kb" ] && echo 1024 > "/sys/block/$bname/queue/read_ahead_kb" 2>/dev/null || true
        [ -e "/sys/block/$bname/queue/max_sectors_kb" ] && echo 2048 > "/sys/block/$bname/queue/max_sectors_kb" 2>/dev/null || true
        [ -e "/sys/block/$bname/queue/scheduler" ] && echo none > "/sys/block/$bname/queue/scheduler" 2>/dev/null || true
    done

    # USB CDC ACM Serial Function (Native Windows COM Port!)
    mkdir -p functions/acm.usb0 2>/dev/null || true

    # USB Ethernet Function (ECM)
    if [ -d /sys/module/usb_f_ecm ] || modprobe usb_f_ecm 2>/dev/null; then
        mkdir -p functions/ecm.usb0 2>/dev/null || true
    fi

    mkdir -p configs/c.1/strings/0x409
    echo "Dual Storage + Serial + Network" > configs/c.1/strings/0x409/configuration
    echo 500 > configs/c.1/MaxPower

    ln -s functions/mass_storage.usb0 configs/c.1/ 2>/dev/null || true
    [ -d functions/acm.usb0 ] && ln -s functions/acm.usb0 configs/c.1/ 2>/dev/null || true
    [ -d functions/ecm.usb0 ] && ln -s functions/ecm.usb0 configs/c.1/ 2>/dev/null || true

    UDC=""
    for u in /sys/class/udc/*; do
        if [ -e "$u" ]; then
            UDC=$(basename "$u")
            break
        fi
    done

    if [ -n "$UDC" ]; then
        echo "$UDC" > UDC
        log "USB Gadget LIVE on host via UDC: $UDC!"
        mdev -s 2>/dev/null
        if [ -d /sys/class/net/usb0 ]; then
            ifconfig usb0 192.168.7.2 netmask 255.255.255.0 up 2>/dev/null
        fi
    fi
fi

# 5. START LED & SD HOTPLUG MONITORS IMMEDIATELY
/usr/local/bin/led-disk-monitor.sh "$EMMC_DEV" "$SD_DEV" &
/usr/local/bin/sd-hotplug-monitor.sh &

log "=== Storage & USB Serial exposed in < 3s! Launching network in background... ==="

# 6. BACKGROUND PROVISIONING SERVICE (WiFi, Ethernet, SSH, Diagnostics)
(
    BOOT_DEV="${SD_DEV:-$EMMC_DEV}"
    BOOT_PART=""
    if [ -n "$BOOT_DEV" ]; then
        for p in "${BOOT_DEV}p1" "${BOOT_DEV}1"; do
            if [ -b "$p" ]; then
                BOOT_PART="$p"
                break
            fi
        done
    fi

    WIFI_SSID=""
    WIFI_PSK=""

    if [ -n "$BOOT_PART" ]; then
        mkdir -p /mnt/boot
        # Mount strictly read-only to avoid any filesystem conflicts with the USB host!
        if mount -o ro "$BOOT_PART" /mnt/boot 2>/dev/null; then
            log "Mounted boot partition $BOOT_PART (read-only) to parse configuration..."

            # Parse wifi.txt (Robust loop supporting quotes, spaces, uppercase/lowercase)
            if [ -f /mnt/boot/wifi.txt ]; then
                while IFS='=' read -r key val || [ -n "$key" ]; do
                    clean_key=$(echo "$key" | tr -d ' \t\r' | tr '[:upper:]' '[:lower:]')
                    case "$clean_key" in
                        \#*|"") continue ;;
                        ssid)
                            WIFI_SSID=$(echo "$val" | tr -d '\r"' | sed -e 's/^[ \t]*//;s/[ \t]*$//')
                            ;;
                        psk)
                            WIFI_PSK=$(echo "$val" | tr -d '\r"' | sed -e 's/^[ \t]*//;s/[ \t]*$//')
                            ;;
                    esac
                done < /mnt/boot/wifi.txt
                [ "$WIFI_SSID" = "YourWiFiNetworkName" ] && WIFI_SSID=""
                if [ -n "$WIFI_SSID" ]; then
                    log "Parsed wifi.txt: SSID='$WIFI_SSID'"
                fi
            fi

            # Parse firstrun.sh
            if [ -z "$WIFI_SSID" ] && [ -f /mnt/boot/firstrun.sh ]; then
                wlan_line=$(grep -E "(set_wlan|wpa_passphrase)" /mnt/boot/firstrun.sh 2>/dev/null | head -n 1)
                if [ -n "$wlan_line" ]; then
                    WIFI_SSID=$(echo "$wlan_line" | awk -F"'" '{print $2}')
                    WIFI_PSK=$(echo "$wlan_line" | awk -F"'" '{print $4}')
                fi
            fi

            # Parse network-config
            if [ -z "$WIFI_SSID" ] && [ -f /mnt/boot/network-config ]; then
                WIFI_SSID=$(awk -F'"' '/access-points:/{getline; print $2}' /mnt/boot/network-config)
                WIFI_PSK=$(awk -F'"' '/password:/{print $2}' /mnt/boot/network-config)
            fi

            # Parse wpa_supplicant.conf
            if [ -z "$WIFI_SSID" ] && [ -f /mnt/boot/wpa_supplicant.conf ]; then
                cp /mnt/boot/wpa_supplicant.conf /etc/wpa_supplicant.conf
                chmod 600 /etc/wpa_supplicant.conf
                WIFI_SSID="configured via wpa_supplicant.conf"
            fi

            # Write wpa_supplicant.conf if SSID is present
            if [ -n "$WIFI_SSID" ] && [ "$WIFI_SSID" != "configured via wpa_supplicant.conf" ]; then
                cat <<EOF > /etc/wpa_supplicant.conf
ctrl_interface=/var/run/wpa_supplicant
update_config=1
network={
    ssid="$WIFI_SSID"
    psk="$WIFI_PSK"
}
EOF
                chmod 600 /etc/wpa_supplicant.conf
                log "Generated /etc/wpa_supplicant.conf for: $WIFI_SSID"
            fi

            # Unmount boot partition immediately so SD card is 100% unlocked for host OS
            umount /mnt/boot 2>/dev/null || true
            log "Unmounted boot partition. SD card is completely unlocked."
        fi
    fi

    # Start Ethernet DHCP
    for eth in eth0 eth1 end0; do
        if [ -d "/sys/class/net/$eth" ]; then
            log "Configuring Ethernet DHCP on $eth..."
            ifconfig "$eth" up 2>/dev/null
            udhcpc -b -i "$eth" -s /usr/share/udhcpc/default.script 2>/dev/null &
        fi
    done

    # Load All WiFi Drivers & Unblock RF
    log "Unblocking RF and loading WiFi driver modules..."
    rfkill unblock all 2>/dev/null || true
    modprobe aic8800_bsp 2>/dev/null || true
    modprobe aic8800_fdrv 2>/dev/null || true
    modprobe aic8800_btlpm 2>/dev/null || true
    modprobe dhd_static_buf 2>/dev/null || true
    modprobe bcmdhd 2>/dev/null || true
    modprobe brcmutil 2>/dev/null || true
    modprobe brcmfmac 2>/dev/null || true

    # Wait up to 3s for wlan0 to register
    for i in $(seq 1 15); do
        [ -d /sys/class/net/wlan0 ] && break
        usleep 200000
    done

    if [ -d /sys/class/net/wlan0 ]; then
        log "Found wlan0 interface!"
        ifconfig wlan0 up 2>/dev/null
        if [ -f /etc/wpa_supplicant.conf ]; then
            log "Connecting to WiFi ($WIFI_SSID)..."
            mkdir -p /var/run/wpa_supplicant
            wpa_supplicant -B -i wlan0 -c /etc/wpa_supplicant.conf -Dnl80211,wext -f /var/log/wpa_supplicant.log 2>/dev/null || wpa_supplicant -B -i wlan0 -c /etc/wpa_supplicant.conf
            udhcpc -b -i wlan0 -s /usr/share/udhcpc/default.script 2>/dev/null &
        fi
    else
        log "wlan0 not found after loading drivers. Check dmesg."
    fi

    # Start Dropbear SSH Daemon
    log "Starting Dropbear SSH server on port 22..."
    mkdir -p /etc/dropbear /var/run
    [ -f /etc/dropbear/dropbear_ecdsa_host_key ] || dropbearkey -t ecdsa -f /etc/dropbear/dropbear_ecdsa_host_key 2>/dev/null || true
    [ -f /etc/dropbear/dropbear_rsa_host_key ] || dropbearkey -t rsa -s 2048 -f /etc/dropbear/dropbear_rsa_host_key 2>/dev/null || true
    /usr/sbin/dropbear -R -B -p 22 2>/dev/null
    log "Dropbear SSH daemon active."
) &
