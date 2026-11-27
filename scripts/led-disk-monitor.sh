#!/bin/sh
# /usr/local/bin/led-disk-monitor.sh
# Dual-Drive LED activity & Alive-Heartbeat monitor:
# - Active Writing: Rapid strobe / fast flash (60ms)
# - Active Verifying: Rhythmic medium pulse (150ms)
# - Connected & Idle: Brief 30ms "heartbeat blip" every 2.5 seconds to show life!

TARGET1="$1"
TARGET2="$2"

LED=""
for l in /sys/class/leds/*green* /sys/class/leds/*heartbeat* /sys/class/leds/*user* /sys/class/leds/*status* /sys/class/leds/*; do
    if [ -d "$l" ]; then
        LED="$l"
        break
    fi
done

if [ -z "$LED" ]; then
    echo "No LED found in /sys/class/leds!"
    exit 0
fi

echo "Monitoring disk activity on [${TARGET1:-none}, ${TARGET2:-none}] with LED: $(basename "$LED")"

# Reset LED trigger to manual control
echo none > "$LED/trigger" 2>/dev/null
echo 0 > "$LED/brightness" 2>/dev/null

if [ "$TARGET1" = "error" ]; then
    while true; do
        echo 1 > "$LED/brightness"
        usleep 80000
        echo 0 > "$LED/brightness"
        usleep 80000
    done
fi

DEV1_NAME=$(basename "$TARGET1" 2>/dev/null)
DEV2_NAME=$(basename "$TARGET2" 2>/dev/null)

STAT1="/sys/block/$DEV1_NAME/stat"
STAT2="/sys/block/$DEV2_NAME/stat"

get_total_stats() {
    local r1=0 w1=0 r2=0 w2=0
    if [ -f "$STAT1" ]; then
        read -r _ _ r1 _ _ _ w1 _ < "$STAT1"
    fi
    if [ -f "$STAT2" ]; then
        read -r _ _ r2 _ _ _ w2 _ < "$STAT2"
    fi
    total_r=$(( ${r1:-0} + ${r2:-0} ))
    total_w=$(( ${w1:-0} + ${w2:-0} ))
}

get_total_stats
prev_r=$total_r
prev_w=$total_w
idle_ticks=0

set_led() {
    echo "$1" > "$LED/brightness"
}

while true; do
    get_total_stats

    delta_r=$(( total_r - prev_r ))
    delta_w=$(( total_w - prev_w ))
    prev_r=$total_r
    prev_w=$total_w

    if [ "$delta_w" -gt 0 ]; then
        # Actively WRITING: Fast rapid strobe
        idle_ticks=0
        set_led 1
        usleep 60000
        set_led 0
        usleep 60000
    elif [ "$delta_r" -gt 0 ]; then
        # Actively VERIFYING: Medium pulse
        idle_ticks=0
        set_led 1
        usleep 150000
        set_led 0
        usleep 150000
    else
        # IDLE: Heartbeat blip every ~2.5 seconds (25 ticks of 100ms)
        idle_ticks=$(( idle_ticks + 1 ))
        if [ "$idle_ticks" -ge 25 ]; then
            # Single quick 30ms blip to show life
            set_led 1
            usleep 30000
            set_led 0
            idle_ticks=0
        else
            set_led 0
            usleep 100000
        fi
    fi
done
