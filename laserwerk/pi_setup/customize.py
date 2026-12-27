"""What goes onto the boot partition so the Pi starts ready: host name, user with the PC's SSH key and
sudo without password, WLAN, time zone, keyboard. Two formats, chosen by the image list:

cloud-init  (Raspberry Pi OS from Trixie on, "cloudinit-rpi"): user-data, network-config, meta-data
            and "ds=nocloud;i=<id>" in cmdline.txt - the same files Raspberry Pi Imager writes.
systemd     (Legacy/Bookworm): firstrun.sh, started once through systemd.run in cmdline.txt.

Without a password the user can log in only with the SSH key (the PC keeps the key)."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shlex
import time
from dataclasses import dataclass

HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


@dataclass
class Settings:
    hostname: str = "axolbeam-pi"
    user: str = "pi"
    ssh_key: str = ""                   # one line "ssh-ed25519 AAAA... comment"
    wifi_ssid: str = ""
    wifi_password: str = ""
    country: str = "DE"
    timezone: str = "Europe/Berlin"
    keymap: str = "de"
    password: str = ""                  # optional; empty = log in with the key only

    def problems(self) -> list[str]:
        p = []
        if not HOST_RE.match(self.hostname or ""):
            p.append("Name des Pi: nur Kleinbuchstaben, Ziffern und Bindestrich (z. B. axolbeam-pi)")
        if not USER_RE.match(self.user or "") or self.user == "root":
            p.append("Benutzername: Kleinbuchstaben und Ziffern, nicht root")
        if not re.match(r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-\S+) \S+", (self.ssh_key or "").strip()):
            p.append("SSH-Schlüssel fehlt")
        if self.wifi_ssid and not 8 <= len(self.wifi_password) <= 63:
            p.append("WLAN-Passwort: 8 bis 63 Zeichen")
        if not re.match(r"^[A-Z]{2}$", self.country or ""):
            p.append("WLAN-Land: zwei Großbuchstaben (DE)")
        if self.password and len(self.password) < 6:
            p.append("Passwort: mindestens 6 Zeichen (oder leer lassen)")
        return p


# ---------------------------------------------------------------- SHA-512 crypt ($6$, glibc)
_B64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def sha512_crypt(password: str, salt: str | None = None, rounds: int = 5000) -> str:
    """The $6$ hash Linux keeps in /etc/shadow (Python 3.13 has no crypt module any more)."""
    if salt is None:
        salt = "".join(secrets.choice(_B64) for _ in range(16))
    salt = salt[:16]
    pw = password.encode("utf-8")
    sb = salt.encode("ascii")
    b = hashlib.sha512(pw + sb + pw).digest()
    a = hashlib.sha512(pw + sb)
    n = len(pw)
    while n > 64:
        a.update(b)
        n -= 64
    a.update(b[:n])
    n = len(pw)
    while n:
        a.update(b if n & 1 else pw)
        n >>= 1
    a = a.digest()
    dp = hashlib.sha512(pw * len(pw)).digest()
    p = (dp * (len(pw) // 64 + 1))[:len(pw)]
    ds = hashlib.sha512(sb * (16 + a[0])).digest()
    s = (ds * (len(sb) // 64 + 1))[:len(sb)]
    c = a
    for i in range(rounds):
        h = hashlib.sha512()
        h.update(p if i & 1 else c)
        if i % 3:
            h.update(s)
        if i % 7:
            h.update(p)
        h.update(c if i & 1 else p)
        c = h.digest()
    order = [(0, 21, 42), (22, 43, 1), (44, 2, 23), (3, 24, 45), (25, 46, 4), (47, 5, 26), (6, 27, 48),
             (28, 49, 7), (50, 8, 29), (9, 30, 51), (31, 52, 10), (53, 11, 32), (12, 33, 54), (34, 55, 13),
             (56, 14, 35), (15, 36, 57), (37, 58, 16), (59, 17, 38), (18, 39, 60), (40, 61, 19),
             (62, 20, 41)]
    out = []

    def enc(v: int, n: int) -> None:
        for _ in range(n):
            out.append(_B64[v & 0x3F])
            v >>= 6
    for x, y, z in order:
        enc((c[x] << 16) | (c[y] << 8) | c[z], 4)
    enc(c[63], 2)
    head = "$6$" + (f"rounds={rounds}$" if rounds != 5000 else "")
    return head + salt + "$" + "".join(out)


# ---------------------------------------------------------------- cloud-init
def _q(s: str) -> str:
    """A YAML string: JSON strings are valid YAML double-quoted scalars."""
    return json.dumps(s, ensure_ascii=False)


def cloud_init_files(st: Settings, instance_id: str | None = None) -> dict[str, str]:
    iid = instance_id or f"laserwerk-{int(time.time())}"
    lines = ["#cloud-config", "manage_resolv_conf: false", "",
             f"hostname: {st.hostname}", "manage_etc_hosts: true",
             "packages:", "- avahi-daemon",
             "apt:", "  preserve_sources_list: true", "  conf: |", "    Acquire {", '      Check-Date "false";',
             "    };",
             f"timezone: {st.timezone}",
             "keyboard:", "  model: pc105", f"  layout: {_q(st.keymap)}",
             "users:", f"- name: {st.user}", "  shell: /bin/bash",
             "  sudo: ALL=(ALL) NOPASSWD:ALL"]
    if st.password:
        lines += ["  lock_passwd: false", f"  passwd: {_q(sha512_crypt(st.password))}"]
    else:
        lines += ["  lock_passwd: true"]
    lines += ["  ssh_authorized_keys:", f"    - {_q(st.ssh_key.strip())}",
              "enable_ssh: true", "ssh_pwauth: false", ""]
    net = ["network:", "  version: 2", "  ethernets:", "    eth0:", "      dhcp4: true", "      dhcp6: true",
           "      optional: true"]
    if st.wifi_ssid:
        net += ["  wifis:", "    wlan0:", "      dhcp4: true", f"      regulatory-domain: {_q(st.country)}",
                "      access-points:", f"        {_q(st.wifi_ssid)}:", f"          password: {_q(st.wifi_password)}",
                "      optional: true"]
    return {"user-data": "\n".join(lines), "network-config": "\n".join(net) + "\n",
            "meta-data": f"instance-id: {iid}\n", "__cmdline__": f"ds=nocloud;i={iid} cfg80211.ieee80211_regdom={st.country}"}


# ---------------------------------------------------------------- firstrun.sh (legacy)
def firstrun_files(st: Settings, boot: str = "/boot/firmware") -> dict[str, str]:
    q = shlex.quote
    pw_hash = sha512_crypt(st.password or secrets.token_urlsafe(24))
    hn = q(st.hostname)
    sh = f"""#!/bin/bash
set +e
IC=/usr/lib/raspberrypi-sys-mods/imager_custom
CURRENT_HOSTNAME=$(tr -d " \\t\\n\\r" < /etc/hostname)
if [ -f $IC ]; then
   $IC set_hostname {hn}
else
   echo {hn} > /etc/hostname
   sed -i "s/127.0.1.1.*$CURRENT_HOSTNAME/127.0.1.1\\t"{hn}"/g" /etc/hosts
fi
FIRSTUSER=$(getent passwd 1000 | cut -d: -f1)
if [ -f /usr/lib/userconf-pi/userconf ]; then
   /usr/lib/userconf-pi/userconf {q(st.user)} {q(pw_hash)}
fi
{"passwd -l " + q(st.user) if not st.password else ": key and password"}
if [ -f $IC ]; then
   $IC enable_ssh -k {q(st.ssh_key.strip())}
else
   install -o {q(st.user)} -m 700 -d /home/{st.user}/.ssh
   echo {q(st.ssh_key.strip())} > /home/{st.user}/.ssh/authorized_keys
   chown {q(st.user)}: /home/{st.user}/.ssh/authorized_keys
   chmod 600 /home/{st.user}/.ssh/authorized_keys
   echo 'PasswordAuthentication no' >> /etc/ssh/sshd_config
   systemctl enable ssh
fi
echo {q(st.user + " ALL=(ALL) NOPASSWD:ALL")} > /etc/sudoers.d/010_laserwerk-nopasswd
chmod 440 /etc/sudoers.d/010_laserwerk-nopasswd
"""
    if st.wifi_ssid:
        sh += f"if [ -f $IC ]; then $IC set_wlan {q(st.wifi_ssid)} {q(st.wifi_password)} {q(st.country)}; fi\n"
    sh += f"""if [ -f $IC ]; then
   $IC set_keymap {q(st.keymap)}
   $IC set_timezone {q(st.timezone)}
fi
rm -f {boot}/firstrun.sh
sed -i 's| systemd.run.*||g' {boot}/cmdline.txt
exit 0
"""
    return {"firstrun.sh": sh,
            "__cmdline__": f"systemd.run={boot}/firstrun.sh systemd.run_success_action=reboot "
                           "systemd.unit=kernel-command-line.target"}


def files_for(st: Settings, cloud_init: bool) -> dict[str, str]:
    return cloud_init_files(st) if cloud_init else firstrun_files(st)


def apply(boot_dir: str, files: dict[str, str]) -> list[str]:
    """Write the files onto the mounted boot partition and add the kernel options to cmdline.txt
    (one line, spaces; existing options of the same kind are replaced). Returns the written names."""
    cmd_path = os.path.join(boot_dir, "cmdline.txt")
    with open(cmd_path, encoding="utf-8") as f:
        cmd = f.read().strip().replace("\r", " ").replace("\n", " ")
    written = []
    for name, text in files.items():
        if name == "__cmdline__":
            continue
        with open(os.path.join(boot_dir, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        written.append(name)
    extra = files.get("__cmdline__", "")
    keys = {o.split("=", 1)[0] for o in extra.split()}
    keep = [o for o in cmd.split() if o.split("=", 1)[0] not in keys]
    with open(cmd_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(" ".join(keep + extra.split()) + "\n")
    written.append("cmdline.txt")
    return written


def ssh_key_pair(folder: str) -> tuple[str, str]:
    """(private key path, public key line) - made once with ssh-keygen (Windows 10/11 has it)."""
    import subprocess
    os.makedirs(folder, exist_ok=True)
    key = os.path.join(folder, "id_ed25519")
    if not os.path.exists(key):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "laserwerk-pi-setup", "-f", key],
                       check=True, capture_output=True, timeout=60, creationflags=flags)
    with open(key + ".pub", encoding="utf-8") as f:
        return key, f.read().strip()


def b64(s: str) -> str:
    return base64.b64encode(s.encode("utf-8")).decode("ascii")
