#!/usr/bin/env bash
# AxolBeam-Pi: remove what install.sh set up. Runs on the Pi as root:
#
#   sudo bash install/pi/uninstall.sh            service, udev rule, program; jobs and pairings stay
#   sudo bash install/pi/uninstall.sh --purge    also /var/lib/laserwerk-pi, /etc/laserwerk-pi, user laserwerk
#
#   --dry-run    print every action, change nothing
#   --root DIR   work below DIR and skip all system commands (tests)
# The apt packages (python3-serial, ...) stay: other programs may use them.
set -euo pipefail

SERVICE=laserwerk-pi
SERVICE_USER=laserwerk
ROOT=""
DRY=0
PURGE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1 ;;
        --purge) PURGE=1 ;;
        --root) ROOT=$(cd "${2:?--root braucht einen Ordner}" && pwd); shift ;;
        -h|--help) sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $1 (--help)" >&2; exit 2 ;;
    esac
    shift
done

CHANGES=0
info() { printf '%s\n' "$*"; }
system() { [ -z "$ROOT" ]; }
change() {
    local what=$1
    shift
    CHANGES=$((CHANGES + 1))
    if [ "$DRY" = 1 ]; then
        info "  [Dry run] $what"
        return 0
    fi
    info "  $what"
    "$@"
}

if system && [ "$DRY" = 0 ] && [ "$(id -u)" != 0 ]; then
    echo "ERROR: run with sudo: sudo bash $0" >&2
    exit 1
fi
info "Remove AxolBeam-Pi${ROOT:+ (target: $ROOT)}"

if system; then
    if systemctl is-active -q "$SERVICE" 2>/dev/null; then
        change "Stop service" systemctl stop "$SERVICE"
    fi
    if systemctl is-enabled -q "$SERVICE" 2>/dev/null; then
        change "Disable service at boot" systemctl disable "$SERVICE"
    fi
fi

# fixed paths only; each removal is one constant path below the optional --root folder
for f in /etc/systemd/system/laserwerk-pi.service \
         /etc/udev/rules.d/99-laserwerk-laser.rules \
         /etc/systemd/system.conf.d/laserwerk-watchdog.conf \
         /etc/NetworkManager/conf.d/laserwerk-wifi-powersave.conf \
         /usr/local/bin/axolbeam-pi /usr/local/bin/laserwerk-pi; do
    if [ -e "$ROOT$f" ]; then
        change "$f (remove)" rm -f -- "$ROOT$f"
    fi
done

if [ -e "$ROOT/opt/laserwerk-pi" ]; then
    change "Application /opt/laserwerk-pi (remove)" rm -r --one-file-system -- "$ROOT/opt/laserwerk-pi"
fi

if [ "$PURGE" = 1 ]; then
    if [ -e "$ROOT/var/lib/laserwerk-pi" ]; then
        change "Jobs and pairings /var/lib/laserwerk-pi (remove)" \
            rm -r --one-file-system -- "$ROOT/var/lib/laserwerk-pi"
    fi
    if [ -e "$ROOT/etc/laserwerk-pi" ]; then
        change "Settings /etc/laserwerk-pi (remove)" rm -r --one-file-system -- "$ROOT/etc/laserwerk-pi"
    fi
    if [ -e "$ROOT/etc/sudoers.d/laserwerk-cam" ]; then          # the cameras stay without --purge and need it
        change "/etc/sudoers.d/laserwerk-cam (remove)" rm -f -- "$ROOT/etc/sudoers.d/laserwerk-cam"
    fi
    if system && id -u "$SERVICE_USER" >/dev/null 2>&1; then
        change "User $SERVICE_USER (remove)" userdel "$SERVICE_USER"
    fi
else
    info "  Kept: /var/lib/laserwerk-pi (jobs, pairings, certificate), /etc/laserwerk-pi, User $SERVICE_USER"
fi

if system && [ "$CHANGES" -gt 0 ]; then
    change "systemctl daemon-reload" systemctl daemon-reload
    change "Reload udev rules" udevadm control --reload-rules
fi

info ""
if [ "$DRY" = 1 ]; then
    info "Dry run: $CHANGES changes required"
else
    info "Done: $CHANGES changes"
fi
