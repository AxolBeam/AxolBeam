#!/usr/bin/env bash
# AxolBeam-Pi: update. Runs on the Pi as root, three ways:
#
#   sudo bash install/pi/update.sh                        git pull in this checkout, then install.sh --update
#   sudo bash install/pi/update.sh axolbeam-pi.tar.gz    bundle from install_pi.ps1 (uses its own install.sh)
#   sudo bash install/pi/update.sh axolbeam-0.2.0-py3-none-any.whl
#                                                         wheel of the axolbeam package (only unpacked, no pip)
#
# Other options (--dry-run, --force, --yes, --usb-port) go to install.sh. While a job runs the update
# is refused (install.sh --update), unless --force. If the new version does not start within 30 s,
# install.sh switches back to the previous one.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
ARCHIVE=""
PASS=()
DRY=0
while [ $# -gt 0 ]; do
    case "$1" in
        *.whl|*.tar.gz|*.tgz) ARCHIVE=$1 ;;
        --dry-run) DRY=1; PASS+=("$1") ;;
        --usb-port) PASS+=("$1" "${2:?}"); shift ;;
        -h|--help) sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) PASS+=("$1") ;;
    esac
    shift
done

if [ -z "$ARCHIVE" ]; then
    if [ -d "$REPO/.git" ]; then
        owner=$(stat -c %U "$REPO")
        if [ "$DRY" = 1 ]; then
            echo "  [Dry run] git pull --ff-only in $REPO (as $owner)"
        else
            echo "git pull in $REPO"
            if [ "$(id -u)" = 0 ] && [ "$owner" != root ]; then
                runuser -u "$owner" -- git -C "$REPO" pull --ff-only
            else
                git -C "$REPO" pull --ff-only
            fi
        fi
    else
        echo "No Git checkout at $REPO. Installing local files."
    fi
    exec bash "$HERE/install.sh" --update "${PASS[@]}"
fi

[ -f "$ARCHIVE" ] || { echo "ERROR: File not found: $ARCHIVE" >&2; exit 1; }
WORK=$(mktemp -d /tmp/axolbeam-update.XXXXXX)
cleanup() {
    case "$WORK" in
        /tmp/axolbeam-update.??????) rm -r --one-file-system -- "$WORK" ;;
    esac
}
trap cleanup EXIT

case "$ARCHIVE" in
    *.whl)
        echo "Extract wheel: $ARCHIVE"
        python3 -m zipfile -e "$ARCHIVE" "$WORK"
        [ -f "$WORK/axolbeam/pi/__init__.py" ] || { echo "ERROR: wheel does not contain the axolbeam package" >&2; exit 1; }
        bash "$HERE/install.sh" --update --source "$WORK" "${PASS[@]}"
        ;;
    *)
        echo "Extract package: $ARCHIVE"
        tar -xzf "$ARCHIVE" -C "$WORK"
        [ -f "$WORK/install/pi/install.sh" ] || { echo "ERROR: install/pi/install.sh missing from package" >&2; exit 1; }
        bash "$WORK/install/pi/install.sh" --update "${PASS[@]}"
        ;;
esac
