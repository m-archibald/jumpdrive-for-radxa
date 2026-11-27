#!/bin/sh
# /usr/local/bin/sd-hotplug-monitor.sh
# Dynamic Hardware MicroSD Hotplug & Eject Daemon for Radxa Jumpdrive
# Monitors the physical card-detect pin / block devices and automatically:
# - Ejects the USB LUN when card is pulled (clean host unmount, zero corruption)
# - Re-attaches & exposes the USB LUN when a new card is inserted!

LUN0_FILE="/sys/kernel/config/usb_gadget/flasher/functions/mass_storage.usb0/lun.0/file"
LOG_FILE="/var/log/jumpdrive.log"

log() {
    echo "$@"
    echo "$@" >> "$LOG_FILE" 2>/dev/null
}

# Find LED for visual confirmation
LED=""
for l in /sys/class/leds/*green* /sys/class/leds/*heartbeat* /sys/class/leds/*user* /sys/class/leds/*status* /sys/class/leds/*; do
    if [ -d "$l" ]; then
        LED="$l"
        break
    fi
done

blink_event() {
    local count="$1"
    [ -n "$LED" ] || return
    (
        for _ in $(seq 1 "$count"); do
            echo 1 > "$LED/brightness" 2>/dev/null
            usleep 70000
            echo 0 > "$LED/brightness" 2>/dev/null
            usleep 70000
        done
    ) &
}

get_sd_dev() {
    for dev in /sys/block/mmcblk*; do
        [ -e "$dev" ] || continue
        name=$(basename "$dev")
        case "$name" in *p[0-9]*|*boot[0-9]*|*rpmb*) continue ;; esac

        # If device has boot0 partition or is MMC type, it is internal eMMC
        if [ -e "/dev/${name}boot0" ] || [ -d "/sys/block/$name/${name}boot0" ]; then
            continue
        fi
        dtype=$(cat "$dev/device/type" 2>/dev/null)
        if [ "$dtype" = "MMC" ]; then
            continue
        fi

        # Found MicroSD block device
        echo "/dev/$name"
        return 0
    done
    return 1
}

CURRENT_SD=$(get_sd_dev)

while true; do
    sleep 1
    [ -f "$LUN0_FILE" ] || continue

    NEW_SD=$(get_sd_dev)

    if [ -n "$CURRENT_SD" ] && [ -z "$NEW_SD" ]; then
        # Card was physically pulled from slot!
        log "[Hotplug] MicroSD card removed from slot! Ejecting USB LUN 0..."
        echo "" > "$LUN0_FILE" 2>/dev/null
        blink_event 2
        CURRENT_SD=""
    elif [ -z "$CURRENT_SD" ] && [ -n "$NEW_SD" ]; then
        # New card was physically inserted into slot!
        bname=$(basename "$NEW_SD")
        [ -e "/sys/block/$bname/queue/read_ahead_kb" ] && echo 1024 > "/sys/block/$bname/queue/read_ahead_kb" 2>/dev/null || true
        [ -e "/sys/block/$bname/queue/max_sectors_kb" ] && echo 2048 > "/sys/block/$bname/queue/max_sectors_kb" 2>/dev/null || true
        [ -e "/sys/block/$bname/queue/scheduler" ] && echo none > "/sys/block/$bname/queue/scheduler" 2>/dev/null || true

        log "[Hotplug] MicroSD card inserted ($NEW_SD)! Attaching to USB LUN 0..."
        echo "$NEW_SD" > "$LUN0_FILE" 2>/dev/null
        blink_event 3
        CURRENT_SD="$NEW_SD"
    fi
done
