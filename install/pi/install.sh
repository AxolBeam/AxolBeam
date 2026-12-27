#!/usr/bin/env bash
# Laserwerk-Pi installer for Raspberry Pi OS (Bookworm, 64 bit). Runs on the Pi as root:
#
#   sudo bash install/pi/install.sh            (from a repo checkout or an unpacked bundle)
#
# What it does: checks the system, shows the apt package list
# and installs it (no pip), creates the user "laserwerk" (groups dialout, gpio, video), copies the
# Pi part of the laserwerk package into /opt/laserwerk-pi/releases/<version>-<hash> with the link
# "current", a venv (system site packages, for python3-serial), /var/lib/laserwerk-pi (0700),
# /etc/laserwerk-pi/laserwerk-pi.env, the udev rule (/dev/laserwerk-laser, -hupcl), the systemd
# service (Type=notify, WatchdogSec, Restart=always), the hardware watchdog, WLAN power saving off,
# starts the service (with rollback to the previous release if it does not come up within 30 s)
# and prints the first pairing code.
#
# Repeatable: a second run changes nothing. Options:
#   --dry-run        print every action, change nothing ("0 Änderungen" after a complete install)
#   --update         update only: no pairing code, refused while a job runs (unless --force)
#   --source DIR     take the laserwerk package from DIR (default: two folders above this script)
#   --usb-port PORT  bind the udev rule to one USB socket (e.g. 1-1.3) if several CH340 are plugged in
#   --pair           open a pairing window at the end even if a PC is paired already
#   --yes            do not ask before apt
#   --force          update even while a job runs
#   --root DIR       write the files below DIR and skip all system commands (tests on other machines)
set -euo pipefail
umask 022

PREFIX=/opt/laserwerk-pi
DATA=/var/lib/laserwerk-pi
ETC=/etc/laserwerk-pi
SERVICE=laserwerk-pi
SERVICE_USER=laserwerk
DEVICE_LINK=laserwerk-laser
APT_PACKAGES="python3 python3-venv python3-serial openssl"
KEEP_RELEASES=3
HEALTH_SECONDS=30

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SRC=$(cd "$HERE/../.." && pwd)
ROOT=""
DRY=0
UPDATE=0
PAIR=0
YES=0
FORCE=0
USB_PORT=""

while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1 ;;
        --update) UPDATE=1 ;;
        --pair) PAIR=1 ;;
        --yes|-y) YES=1 ;;
        --force) FORCE=1 ;;
        --source) SRC=$(cd "${2:?--source braucht einen Ordner}" && pwd); shift ;;
        --usb-port) USB_PORT=${2:?--usb-port braucht einen Wert wie 1-1.3}; shift ;;
        --root) ROOT=$(cd "${2:?--root braucht einen Ordner}" && pwd); shift ;;
        -h|--help) sed -n '2,27p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unbekannte Option: $1 (--help)" >&2; exit 2 ;;
    esac
    shift
done

CHANGES=0
info() { printf '%s\n' "$*"; }
warn() { printf 'WARNUNG: %s\n' "$*" >&2; }
die() { printf 'FEHLER: %s\n' "$*" >&2; exit 1; }
system() { [ -z "$ROOT" ]; }          # true on the real Pi, false with --root

# change DESCRIPTION COMMAND...: one action that changes the system; only printed with --dry-run
change() {
    local what=$1
    shift
    CHANGES=$((CHANGES + 1))
    if [ "$DRY" = 1 ]; then
        info "  [Trockenlauf] $what"
        return 0
    fi
    info "  $what"
    "$@"
}

# a system command under --root: only reported, not counted, not run
skipped() { info "  (übersprungen wegen --root) $*"; }

# ---------------------------------------------------------------------------- checks
MODE_TEXT=""
[ "$DRY" = 1 ] && MODE_TEXT=", Trockenlauf"
info "AxolBeam-Pi einrichten (Quelle: $SRC${ROOT:+, Ziel: $ROOT}$MODE_TEXT)"

if system && [ "$DRY" = 0 ] && [ "$(id -u)" != 0 ]; then
    die "bitte mit sudo starten: sudo bash $0"
fi
[[ "$USB_PORT" =~ ^([0-9]+-[0-9]+(\.[0-9]+)*)?$ ]] || die "--usb-port erwartet z. B. 1-1.3, nicht '$USB_PORT'"

MANIFEST="$HERE/release_files.txt"
[ -f "$MANIFEST" ] || die "release_files.txt fehlt neben install.sh"
FILES=()
while IFS= read -r line || [ -n "$line" ]; do
    line=${line%$'\r'}
    case "$line" in ''|'#'*) continue ;; esac
    [ -f "$SRC/$line" ] || die "Datei fehlt in der Quelle: $SRC/$line"
    FILES+=("$line")
done < "$MANIFEST"
VERSION=$(sed -n 's/^SERVICE_VERSION *= *"\([^"]*\)".*/\1/p' "$SRC/laserwerk/pi/__init__.py")
[ -n "$VERSION" ] || die "SERVICE_VERSION nicht gefunden in laserwerk/pi/__init__.py"

# content hash of the release: same files -> same folder name -> nothing to do on a second run
tree_hash() {   # tree_hash DIR
    local f
    for f in "${FILES[@]}"; do
        printf '%s\n' "$f"
        tr -d '\r' < "$1/$f"
    done | sha256sum | cut -c1-12
}
HASH=$(tree_hash "$SRC")
RELEASE="$VERSION-$HASH"

if system; then
    if [ -r /etc/os-release ]; then
        OS_CODENAME=$(. /etc/os-release && printf '%s' "${VERSION_CODENAME:-}")
        OS_NAME=$(. /etc/os-release && printf '%s' "${PRETTY_NAME:-?}")
        [ "$OS_CODENAME" = bookworm ] || warn "gebaut für Raspberry Pi OS Bookworm, gefunden: $OS_NAME"
    fi
    [ "$(uname -m)" = aarch64 ] || warn "gebaut für 64 bit (aarch64), gefunden: $(uname -m)"
    command -v python3 >/dev/null || die "python3 fehlt (Raspberry Pi OS Lite hat es normalerweise)"
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' \
        || die "Python 3.11 oder neuer nötig, gefunden: $(python3 -V 2>&1)"
    if dpkg-query -W -f='${Status}' brltty 2>/dev/null | grep -q "install ok installed"; then
        warn "brltty ist installiert und belegt gern CH340-Adapter. Falls der Laser fehlt: sudo apt remove brltty"
    fi
fi
info "Version $VERSION, Paket $RELEASE"

# ---------------------------------------------------------------------------- update guard
job_running() {
    local f
    system || return 1
    systemctl is-active -q "$SERVICE" 2>/dev/null || return 1
    for f in "$DATA"/jobs/*/state.json; do
        [ -f "$f" ] || continue
        if grep -qE '"state": *"(läuft|pausiert|stoppt)"' "$f"; then
            return 0
        fi
    done
    return 1
}
if [ "$UPDATE" = 1 ] && [ "$FORCE" = 0 ] && job_running; then
    die "Ein Auftrag läuft gerade. Erst beenden, dann aktualisieren (oder --force)."
fi

# ---------------------------------------------------------------------------- 1. apt packages
info "1. Pakete"
if system; then
    MISSING=()
    for p in $APT_PACKAGES; do
        dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "install ok installed" || MISSING+=("$p")
    done
    if [ ${#MISSING[@]} -eq 0 ]; then
        info "  alle vorhanden: $APT_PACKAGES"
    else
        info "  Diese Pakete werden mit apt installiert: ${MISSING[*]}"
        if [ "$DRY" = 0 ] && [ "$YES" = 0 ]; then
            if [ -t 0 ] || [ -r /dev/tty ]; then
                read -r -p "  Weiter? [J/n] " answer < /dev/tty || die "keine Rückfrage möglich: mit --yes starten"
                case "${answer:-j}" in [JjYy]*) ;; *) die "abgebrochen" ;; esac
            else
                die "keine Rückfrage möglich: mit --yes starten"
            fi
        fi
        change "apt-get update" apt-get update -q
        change "apt-get install ${MISSING[*]}" \
            env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "${MISSING[@]}"
    fi
else
    skipped "apt-get install $APT_PACKAGES"
fi

# ---------------------------------------------------------------------------- 2. user
info "2. Benutzer $SERVICE_USER"
if system; then
    if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
        change "Benutzer $SERVICE_USER anlegen" useradd --system --user-group --home-dir "$DATA" \
            --no-create-home --shell /usr/sbin/nologin --comment "AxolBeam-Pi" "$SERVICE_USER"
    fi
    for g in dialout gpio video; do
        getent group "$g" >/dev/null || continue
        if ! id -nG "$SERVICE_USER" 2>/dev/null | tr ' ' '\n' | grep -qx "$g"; then
            change "$SERVICE_USER in Gruppe $g" usermod -aG "$g" "$SERVICE_USER"
        fi
    done
else
    skipped "useradd $SERVICE_USER, Gruppen dialout gpio video"
fi

# ---------------------------------------------------------------------------- helpers for files
# ensure_dir PATH MODE [OWNER]
ensure_dir() {
    local d="$ROOT$1" mode=$2 owner=${3:-root}
    if [ ! -d "$d" ]; then
        if system; then
            change "Ordner $1 anlegen ($mode)" install -d -m "$mode" "$d"
            [ "$DRY" = 1 ] || chown "$owner:$owner" "$d"
        else
            change "Ordner $1 anlegen ($mode)" mkdir -p "$d"     # no Unix modes below --root
        fi
        return 0
    fi
    if system; then
        [ "$(stat -c %a "$d")" = "${mode#0}" ] || change "Rechte $1 auf $mode" chmod "$mode" "$d"
        [ "$(stat -c %U "$d")" = "$owner" ] || change "Besitzer $1 auf $owner" chown "$owner:$owner" "$d"
    fi
}

# put_file SOURCE TARGET MODE: write only when the content differs
put_file() {
    local src=$1 dst="$ROOT$2" mode=$3
    if [ -f "$dst" ] && cmp -s "$src" "$dst"; then
        if system && [ "$(stat -c %a "$dst")" != "${mode#0}" ]; then
            change "Rechte $2 auf $mode" chmod "$mode" "$dst"
        fi
        return 1
    fi
    change "$2 schreiben" install -D -m "$mode" "$src" "$dst"
    return 0
}

TMPD=$(mktemp -d "${TMPDIR:-/tmp}/laserwerk-install.XXXXXX")
cleanup() {
    rm -f -- "$TMPD"/*
    rmdir -- "$TMPD" 2>/dev/null || true
}
trap cleanup EXIT

# render TEMPLATE -> file in TMPD (placeholders @PREFIX@ @DATA@ @ETC@ @USER@ @DEVICE_LINK@ @USB_MATCH@)
render() {
    local usb=""
    [ -n "$USB_PORT" ] && usb="KERNELS==\"$USB_PORT\", "
    sed -e "s|@PREFIX@|$PREFIX|g" -e "s|@DATA@|$DATA|g" -e "s|@ETC@|$ETC|g" \
        -e "s|@USER@|$SERVICE_USER|g" -e "s|@DEVICE_LINK@|$DEVICE_LINK|g" -e "s|@USB_MATCH@|$usb|g" \
        -e 's/\r$//' "$HERE/files/$1" > "$TMPD/$1"
    printf '%s' "$TMPD/$1"
}

# ---------------------------------------------------------------------------- 3. folders
info "3. Ordner"
ensure_dir "$PREFIX" 0755
ensure_dir "$PREFIX/releases" 0755
ensure_dir "$ETC" 0755
ensure_dir "$DATA" 0700 "$SERVICE_USER"

# ---------------------------------------------------------------------------- 4. release
info "4. Programm $RELEASE"
REL_DIR="$ROOT$PREFIX/releases/$RELEASE"
if [ -d "$REL_DIR" ] && [ "$(tree_hash "$REL_DIR" 2>/dev/null || true)" = "$HASH" ]; then
    info "  unverändert"
else
    copy_release() {
        local new="$ROOT$PREFIX/releases/.neu-$RELEASE" f
        if [ -d "$new" ]; then
            for f in "${FILES[@]}"; do rm -f -- "$new/$f"; done
        fi
        for f in "${FILES[@]}"; do
            install -D -m 0644 "$SRC/$f" "$new/$f"
        done
        printf 'version=%s\nhash=%s\n' "$VERSION" "$HASH" > "$new/RELEASE"
        if [ -d "$REL_DIR" ]; then
            mv -- "$REL_DIR" "$ROOT$PREFIX/releases/.alt-$RELEASE-$$"
        fi
        mv -- "$new" "$REL_DIR"
        if system; then
            "$PREFIX/venv/bin/python" -m compileall -q "$REL_DIR" >/dev/null 2>&1 \
                || python3 -m compileall -q "$REL_DIR" >/dev/null 2>&1 || true
        fi
    }
    change "Programmdateien nach $PREFIX/releases/$RELEASE kopieren (${#FILES[@]} Dateien)" copy_release
fi

# ---------------------------------------------------------------------------- 5. venv
info "5. Python-Umgebung"
if system; then
    if [ ! -x "$PREFIX/venv/bin/python" ] || ! "$PREFIX/venv/bin/python" -c 'import serial' 2>/dev/null; then
        change "venv $PREFIX/venv anlegen (mit Systempaketen, ohne pip)" \
            python3 -m venv --clear --system-site-packages --without-pip "$PREFIX/venv"
    else
        info "  vorhanden"
    fi
else
    skipped "python3 -m venv --system-site-packages --without-pip $PREFIX/venv"
fi

# ---------------------------------------------------------------------------- 6. current link
info "6. Verweis current"
CUR_LINK="$ROOT$PREFIX/current"
PREVIOUS=$(readlink "$CUR_LINK" 2>/dev/null || true)
if [ "$PREVIOUS" = "releases/$RELEASE" ]; then
    info "  zeigt schon auf $RELEASE"
    LINK_CHANGED=0
else
    switch_link() {   # atomic: new link next to the old one, then rename over it
        ln -sfn "$1" "$CUR_LINK.neu"
        mv -fT -- "$CUR_LINK.neu" "$CUR_LINK"
    }
    change "current -> releases/$RELEASE${PREVIOUS:+ (vorher $PREVIOUS)}" switch_link "releases/$RELEASE"
    LINK_CHANGED=1
fi

# ---------------------------------------------------------------------------- 7. config files
info "7. Einstellungen, udev, systemd"
before=$CHANGES
if [ -f "$ROOT$ETC/laserwerk-pi.env" ]; then
    info "  $ETC/laserwerk-pi.env bleibt (eigene Einstellungen)"
else
    put_file "$(render laserwerk-pi.env)" "$ETC/laserwerk-pi.env" 0644 || true
fi
ENV_CHANGED=$((CHANGES - before))

before=$CHANGES
put_file "$(render 99-laserwerk-laser.rules)" /etc/udev/rules.d/99-laserwerk-laser.rules 0644 || true
RULE_CHANGED=$((CHANGES - before))

before=$CHANGES
put_file "$(render laserwerk-pi.service)" /etc/systemd/system/laserwerk-pi.service 0644 || true
UNIT_CHANGED=$((CHANGES - before))

before=$CHANGES
put_file "$(render laserwerk-watchdog.conf)" /etc/systemd/system.conf.d/laserwerk-watchdog.conf 0644 || true
WATCHDOG_CHANGED=$((CHANGES - before))

if [ -d "$ROOT/etc/NetworkManager" ] || ! system; then
    put_file "$(render laserwerk-wifi-powersave.conf)" \
        /etc/NetworkManager/conf.d/laserwerk-wifi-powersave.conf 0644 || true
fi
put_file "$(render laserwerk-pi)" /usr/local/bin/laserwerk-pi 0755 || true

# ---------------------------------------------------------------------------- 8. data permissions
info "8. Daten $DATA"
if system; then
    for f in clients.json pairing.json tls/key.pem; do
        [ -f "$DATA/$f" ] || continue
        [ "$(stat -c %a "$DATA/$f")" = 600 ] || change "Rechte $DATA/$f auf 0600" chmod 0600 "$DATA/$f"
    done
    if [ -d "$DATA" ] && [ -n "$(find "$DATA" ! -user "$SERVICE_USER" -print -quit 2>/dev/null)" ]; then
        change "Besitzer von $DATA auf $SERVICE_USER" chown -R "$SERVICE_USER:$SERVICE_USER" "$DATA"
    fi
else
    skipped "chmod 0600 clients.json pairing.json tls/key.pem, chown $SERVICE_USER"
fi

# ---------------------------------------------------------------------------- 9. systemd and udev
info "9. Dienst"
if system; then
    [ "$UNIT_CHANGED" = 0 ] || change "systemctl daemon-reload" systemctl daemon-reload
    if [ "$RULE_CHANGED" != 0 ]; then
        change "udev-Regeln neu laden" udevadm control --reload-rules
        change "udev auf angesteckte Laser anwenden" udevadm trigger --subsystem-match=tty --action=add
    fi
    [ "$WATCHDOG_CHANGED" = 0 ] || info "  Hardware-Watchdog wirkt nach dem nächsten Neustart des Pi"
    systemctl is-enabled -q "$SERVICE" 2>/dev/null || change "Dienst beim Systemstart einschalten" \
        systemctl enable "$SERVICE"
    NEED_RESTART=0
    [ "$LINK_CHANGED$UNIT_CHANGED$ENV_CHANGED" = 000 ] || NEED_RESTART=1
    systemctl is-active -q "$SERVICE" 2>/dev/null || NEED_RESTART=1
    if [ "$NEED_RESTART" = 1 ]; then
        healthy() {    # restart waits for READY=1 (Type=notify); then it must stay up for a while
            systemctl restart "$SERVICE" || return 1
            local t=0
            while [ $t -lt 5 ]; do
                sleep 1
                t=$((t + 1))
                systemctl is-active -q "$SERVICE" || return 1
            done
            return 0
        }
        start_checked() {
            if timeout "$HEALTH_SECONDS" bash -c "$(declare -f healthy); SERVICE=$SERVICE; healthy"; then
                info "  Dienst läuft"
                return 0
            fi
            warn "Der Dienst ist nicht innerhalb von $HEALTH_SECONDS s gesund gestartet."
            if [ "$LINK_CHANGED" = 1 ] && [ -n "$PREVIOUS" ] && [ -d "$PREFIX/$PREVIOUS" ]; then
                warn "Rückfall auf $PREVIOUS"
                ln -sfn "$PREVIOUS" "$CUR_LINK.neu"
                mv -fT -- "$CUR_LINK.neu" "$CUR_LINK"
                systemctl restart "$SERVICE" || true
            fi
            journalctl -u "$SERVICE" -n 30 --no-pager >&2 || true
            return 1
        }
        change "Dienst $SERVICE (neu) starten" start_checked || die "Dienst startet nicht (siehe oben)"
    else
        info "  läuft, unverändert"
    fi
else
    skipped "systemctl daemon-reload, enable, restart $SERVICE; udevadm control --reload-rules"
fi

# ---------------------------------------------------------------------------- 10. old releases
info "10. Alte Versionen (die letzten $KEEP_RELEASES bleiben)"
CURRENT_NOW=$(readlink "$CUR_LINK" 2>/dev/null || true)
n=0
for d in $(ls -1t "$ROOT$PREFIX/releases" 2>/dev/null); do
    case "$d" in .alt-*|.neu-*) ;; *) n=$((n + 1)) ;; esac
    [ "releases/$d" = "$CURRENT_NOW" ] && continue
    [[ "$d" =~ ^(\.alt-|\.neu-)?[0-9][0-9A-Za-z.+-]*$ ]] || continue
    if [[ "$d" == .alt-* ]] || [ $n -gt $KEEP_RELEASES ]; then
        change "alte Version $d entfernen" rm -r --one-file-system -- "$ROOT$PREFIX/releases/$d"
    fi
done

# ---------------------------------------------------------------------------- 11. pairing code
if system && [ "$UPDATE" = 0 ]; then
    paired=$(cd "$PREFIX/current" 2>/dev/null && runuser -u "$SERVICE_USER" -- "$PREFIX/venv/bin/python" \
        -m laserwerk.pi clients --data "$DATA" --list 2>/dev/null || true)
    if [ "$PAIR" = 1 ] || [ -z "$paired" ]; then
        if [ "$DRY" = 1 ]; then
            info "  [Trockenlauf] Kopplungscode ausgeben"
        else
            info ""
            /usr/local/bin/laserwerk-pi koppeln || warn "Kopplungscode: sudo laserwerk-pi koppeln"
        fi
    else
        info "  Gekoppelt: $(printf '%s\n' "$paired" | grep -c .) PC(s). Neuer Code: sudo laserwerk-pi koppeln"
    fi
fi

# ---------------------------------------------------------------------------- summary
info ""
if [ "$DRY" = 1 ]; then
    info "Trockenlauf: $CHANGES Änderungen nötig"
elif [ "$CHANGES" = 0 ]; then
    info "Fertig: 0 Änderungen (schon aktuell)"
else
    info "Fertig: $CHANGES Änderungen"
fi
if system && [ "$DRY" = 0 ]; then
    info "AxolBeam findet den Pi unter $(hostname).local ($(hostname -I 2>/dev/null | cut -d' ' -f1)), Port 7420."
fi
