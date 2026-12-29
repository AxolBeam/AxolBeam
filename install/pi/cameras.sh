#!/bin/bash
# Camera streams for AxolBeam on the Pi. Runs as root after install.sh (same user "laserwerk"):
#   sudo bash install/pi/cameras.sh
# Every USB video camera (UVC) gets an MJPEG stream through ustreamer: the first on port 8080, the
# next on 8082, 8083, ... Cameras that send MJPEG themselves are passed through unchanged (no
# re-encoding: a Pi 3 has neither CPU nor USB bandwidth to spare), at most 1920x1080.
# The non-UVC head camera streams separately on port 8081.
# Output for the PC: one line per camera "CAMERA <port> <name>".
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CAM=$HERE/files/cam
ETC=/etc/laserwerk-pi
SERVICE_USER=laserwerk
KEEP=/var/lib/laserwerk-cam          # picture settings made in AxolBeam
MAX_W=1920
MAX_H=1080

info() { printf '%s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "run with sudo"
id "$SERVICE_USER" >/dev/null 2>&1 || die "User $SERVICE_USER is missing. Run install.sh first"

endo=0
devices=$(lsusb 2>/dev/null || true)
if grep -qiE 'ID (2ce3:3828|0329:2022)' <<< "$devices" && [ -f "$CAM/endoskop.py" ]; then
    driver="$CAM/endoskop.py"
    endo=1
elif grep -qi 'ID 2ce3:3828' <<< "$devices"; then
    driver="$CAM/head_camera.py"
    endo=1
fi

pkgs="ustreamer v4l-utils"
[ $endo = 1 ] && pkgs="$pkgs python3-usb"
missing=""
for p in $pkgs; do dpkg -s "$p" >/dev/null 2>&1 || missing="$missing $p"; done
if [ -n "$missing" ]; then
    info "Packages:$missing"
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends $missing >/dev/null
fi
usermod -aG video "$SERVICE_USER"
mkdir -p "$ETC"
install -d -o "$SERVICE_USER" -m 755 "$KEEP"

# Replace legacy camera services.
if [ -f /etc/systemd/system/laserwerk-uebersicht.service ]; then
    systemctl disable --now laserwerk-uebersicht >/dev/null 2>&1 || true
    rm -f /etc/systemd/system/laserwerk-uebersicht.service
fi
install -m 644 "$CAM/axolbeam-cam@.service" /etc/systemd/system/laserwerk-cam@.service
install -d -m 755 /opt/laserwerk-cam
install -m 644 "$CAM/snapshot_full.py" /opt/laserwerk-cam/
systemctl daemon-reload

# best mode of a camera: "FORMAT WxH" - MJPEG up to MAX_W x MAX_H, else YUYV up to 1280x720
best_mode() {
    v4l2-ctl -d "$1" --list-formats-ext 2>/dev/null | python3 -c '
import re, sys
mw, mh = int(sys.argv[1]), int(sys.argv[2])
fmt, modes = None, {}
for line in sys.stdin:
    m = re.search(r"\x27(\w+)\x27", line)
    if m and "[" in line:
        fmt = m.group(1)
        continue
    m = re.search(r"Size: Discrete (\d+)x(\d+)", line)
    if m and fmt:
        modes.setdefault(fmt, set()).add((int(m.group(1)), int(m.group(2))))
for f, lim in (("MJPG", (mw, mh)), ("YUYV", (1280, 720))):
    ok = [s for s in modes.get(f, ()) if s[0] <= lim[0] and s[1] <= lim[1]]
    if ok:
        w, h = max(ok, key=lambda s: s[0] * s[1])
        print(("MJPEG" if f == "MJPG" else "YUYV"), f"{w}x{h}")
        break
' "$MAX_W" "$MAX_H"
}

n=0
port=8080
# Identical cameras can share one by-id link. Prefer physical USB paths.
declare -A seen=()
for dev in /dev/v4l/by-path/*usb*-video-index0 /dev/v4l/by-id/*-video-index0; do
    [ -e "$dev" ] || continue
    real=$(readlink -f "$dev") || continue
    [ -z "${seen[$real]:-}" ] || continue
    seen[$real]=1
    mode=$(best_mode "$dev" || true)
    [ -n "$mode" ] || { info "Skipped (no image format): $dev"; continue; }
    n=$((n + 1))
    fmt=${mode% *}
    res=${mode#* }
    enc=NOOP
    [ "$fmt" = MJPEG ] || enc=CPU
    name=$(basename "$dev" | sed -e 's/^usb-//' -e 's/-video-index0$//' -e 's/_/ /g')
    if [[ "$dev" == /dev/v4l/by-path/* ]]; then
        name=$(cat "/sys/class/video4linux/${real##*/}/name" 2>/dev/null || echo "$name")
    fi
    half=${name:0:$(( (${#name} - 1) / 2 ))}
    [ "$name" = "$half $half" ] && name=$half          # vendor and product often carry the same text
    # Restore settings only for the same camera. New cameras keep their own defaults.
    identity=$(python3 "$CAM/snapshot_full.py" --identify "$dev")
    ctrls=""
    if [ -n "$identity" ] && [ -f "$ETC/cam-$n.env" ] && grep -qxF "DEVICE=$dev" "$ETC/cam-$n.env" &&
        grep -qxF "CAMERA_ID=$identity" "$ETC/cam-$n.env"; then
        ctrls=$(sed -n 's/^CTRLS=//p' "$ETC/cam-$n.env")
    fi
    # set in AxolBeam for this camera: taken over, the file itself starts anew with the new numbers
    if [ -f "$KEEP/cam-$n.env" ]; then
        if [ -n "$identity" ] && grep -qxF "# DEVICE=$dev" "$KEEP/cam-$n.env" &&
            grep -qxF "# CAMERA_ID=$identity" "$KEEP/cam-$n.env"; then
            ctrls=$(sed -n 's/^CTRLS=//p' "$KEEP/cam-$n.env")
        fi
        rm -f "$KEEP/cam-$n.env"
    fi
    cat > "$ETC/cam-$n.env" <<EOF
# $name
DEVICE=$dev
CAMERA_ID=$identity
FORMAT=$fmt
ENCODER=$enc
RES=$res
FPS=10
PORT=$port
CTRLS=$ctrls
EOF
    systemctl enable "laserwerk-cam@$n" >/dev/null 2>&1
    systemctl restart "laserwerk-cam@$n"
    info "CAMERA $port $name ($res)"
    port=$((port + 1))
    [ $port = 8081 ] && port=8082
done
# cameras that are gone: their streams off
for f in "$ETC"/cam-*.env; do
    [ -e "$f" ] || continue
    i=${f##*/cam-}; i=${i%.env}
    if [ "$i" -gt "$n" ]; then
        systemctl disable --now "laserwerk-cam@$i" >/dev/null 2>&1 || true
        rm -f "$f" "$KEEP/cam-$i.env"
    fi
done

# High-resolution stills on cameras with a compatible capture mode.
if [ $n -gt 0 ]; then
    install -m 644 "$CAM/axolbeam-snapshot.service" /etc/systemd/system/laserwerk-snapshot.service
    if visudo -cqf "$CAM/axolbeam-cam.sudoers"; then
        install -m 440 -o root -g root "$CAM/axolbeam-cam.sudoers" /etc/sudoers.d/laserwerk-cam
    else
        info "WARNING: sudoers file rejected. Run setup again to enable full-resolution snapshots"
    fi
    systemctl daemon-reload
    systemctl enable laserwerk-snapshot >/dev/null 2>&1
    systemctl restart laserwerk-snapshot
    info "SNAPSHOT 8090 /snapshot4k"
fi

if [ $endo = 1 ]; then
    install -d -m 755 /opt/laserwerk-cam
    install -d -o "$SERVICE_USER" -m 755 /var/lib/laserwerk-cam
    if [ "$driver" = "$CAM/head_camera.py" ]; then
        install -m 644 "$HERE/../../axolbeam/camera/endoscope_protocol.py" /opt/laserwerk-cam/
    fi
    install -m 644 "$driver" /opt/laserwerk-cam/endoskop.py
    install -m 644 "$CAM/libusb_package.py" "$CAM/endoskop_server.py" /opt/laserwerk-cam/
    install -m 644 "$CAM/99-axolbeam-endoskop.rules" /etc/udev/rules.d/99-laserwerk-endoskop.rules
    udevadm control --reload
    udevadm trigger --subsystem-match=usb --attr-match=idVendor=2ce3 --attr-match=idProduct=3828
    udevadm trigger --subsystem-match=usb --attr-match=idVendor=0329 --attr-match=idProduct=2022
    install -m 644 "$CAM/axolbeam-endoskop.service" /etc/systemd/system/laserwerk-endoskop.service
    systemctl daemon-reload
    systemctl enable laserwerk-endoskop >/dev/null 2>&1
    systemctl restart laserwerk-endoskop
    info "CAMERA 8081 Endoscope (head camera)"
else
    systemctl daemon-reload
fi
[ $n -gt 0 ] || [ $endo = 1 ] || info "No camera found on the Pi."
