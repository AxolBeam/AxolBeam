"""Pairing with a 6-digit code, login with a token, TLS certificate (plan 2.4).

* Pairing: SPAKE2 (a password-authenticated key exchange) over the 2048-bit MODP group of
  RFC 3526 with the 6-digit code as password. Whoever listens or plays the Pi learns nothing to
  test codes offline; every guess needs a try at the real Pi, and three wrong tries use the code
  up (window 10 minutes). Both sides confirm the key with HMACs over a transcript that holds the
  TLS certificate fingerprint each side sees: a man in the middle with another certificate fails.
  The token is derived from the shared key and never goes over the line.
* Login: HMAC-SHA256(sha256(token), nonce_pi + fingerprint); bound to the certificate too.
* clients.json keeps sha256(token). That hash is the HMAC key of the login, so the file is a
  secret like an SSH host key: written with mode 0600, readable only by the service user.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import shutil
import ssl
import subprocess
import time

from .store import atomic_write

PAIR_MINUTES = 10
PAIR_TRIES = 3


def new_code() -> str:
    return f"{secrets.randbelow(10 ** 6):06d}"


def fingerprint_der(der: bytes) -> bytes:
    return hashlib.sha256(der).digest()


def fingerprint_file(certfile: str) -> bytes:
    with open(certfile, encoding="ascii") as f:
        return fingerprint_der(ssl.PEM_cert_to_DER_cert(f.read()))


# ------------------------------------------------------------------ SPAKE2
# RFC 3526 group 14 (safe prime p = 2q + 1). We work in the subgroup of squares (order q).
_P = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
    "83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
    "15728E5A8AACAA68FFFFFFFFFFFFFFFF", 16)
_Q = (_P - 1) // 2
_G = 4                                   # 2 squared: a generator of the order-q subgroup
_LEN = 256


def _hash_to_group(label: bytes) -> int:
    """An element with unknown logarithm: expand the label to 2304 bits, reduce, square."""
    out = b"".join(hashlib.sha512(label + bytes([i])).digest() for i in range(5))[:288]
    return pow(int.from_bytes(out, "big") % _P, 2, _P)


_M = _hash_to_group(b"laserwerk-pi SPAKE2 M")
_N = _hash_to_group(b"laserwerk-pi SPAKE2 N")


def _w(code: str) -> int:
    return int.from_bytes(hashlib.sha512(b"laserwerk-pi pairing code\0" + str(code).encode()).digest(), "big") % _Q


def _element(hexstr: str) -> int:
    try:
        v = int(str(hexstr), 16)
    except ValueError:
        raise ValueError("Kopplungswert ungültig") from None
    if not 1 < v < _P - 1 or pow(v, _Q, _P) != 1:
        raise ValueError("Kopplungswert ungültig")
    return v


def _hex(v: int) -> str:
    return v.to_bytes(_LEN, "big").hex()


class Spake2:
    """One side of SPAKE2. side 'pc' sends X = g^x M^w, side 'pi' sends Y = g^y N^w."""

    def __init__(self, side: str, code: str):
        self.side = side
        self.w = _w(code)
        self.x = secrets.randbelow(_Q - 2) + 1
        mine, self.other_mask = (_M, _N) if side == "pc" else (_N, _M)
        self.msg = _hex(pow(_G, self.x, _P) * pow(mine, self.w, _P) % _P)
        self.key = b""

    def finish(self, other_hex: str, nonce_pi: bytes, fingerprint: bytes) -> bytes:
        other = _element(other_hex)
        k = pow(other * pow(self.other_mask, _Q - self.w % _Q, _P) % _P, self.x, _P)
        pc, pi = (self.msg, other_hex) if self.side == "pc" else (other_hex, self.msg)
        tt = b"|".join([b"LWPI-SPAKE2-v1", nonce_pi, bytes.fromhex(pc), bytes.fromhex(pi), fingerprint,
                        k.to_bytes(_LEN, "big")])
        self.key = hashlib.sha256(tt).digest()
        return self.key


def confirm_mac(key: bytes, side: str) -> str:
    return hmac.new(key, b"confirm " + side.encode(), hashlib.sha256).hexdigest()


def pair_token(key: bytes) -> bytes:
    return hmac.new(key, b"token", hashlib.sha256).digest()


def token_key(token: bytes) -> bytes:
    return hashlib.sha256(token).digest()


def login_mac(token: bytes, nonce_pi: bytes, fingerprint: bytes = b"") -> str:
    return hmac.new(token_key(token), nonce_pi + fingerprint, hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ clients
class ClientStore:
    """clients.json: {id: {name, key (hex sha256 of the token), created}}."""

    def __init__(self, path: str):
        self.path = path

    def _load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, d: dict) -> None:
        atomic_write(self.path, json.dumps(d, indent=1, ensure_ascii=False).encode("utf-8"), mode=0o600)

    def add(self, name: str, token: bytes | None = None) -> tuple[str, bytes]:
        d = self._load()
        cid = secrets.token_hex(6)
        token = token or secrets.token_bytes(32)
        d[cid] = {"name": str(name)[:64], "key": token_key(token).hex(),
                  "created": time.strftime("%Y-%m-%d %H:%M:%S")}
        self._save(d)
        return cid, token

    def verify(self, cid: str, nonce: bytes, mac: str, fingerprint: bytes = b"") -> str | None:
        """Name of the client when the proof fits, else None."""
        e = self._load().get(str(cid))
        if not e or not isinstance(mac, str):
            return None
        want = hmac.new(bytes.fromhex(e["key"]), nonce + fingerprint, hashlib.sha256).hexdigest()
        return e["name"] if hmac.compare_digest(want, mac) else None

    def list(self) -> list[dict]:
        return [{"id": k, "name": v.get("name", ""), "created": v.get("created", "")}
                for k, v in self._load().items()]

    def remove(self, name_or_id: str) -> int:
        d = self._load()
        gone = [k for k, v in d.items() if k == name_or_id or v.get("name") == name_or_id]
        for k in gone:
            del d[k]
        if gone:
            self._save(d)
        return len(gone)

    def clear(self) -> None:
        self._save({})


# ------------------------------------------------------------------ pairing window
class PairingWindow:
    """The open pairing window lives in a file, so `python -m laserwerk.pi pair` can open
    it while the service runs (the service reads the file at every pairing attempt)."""

    def __init__(self, path: str):
        self.path = path

    def open(self, minutes: float = PAIR_MINUTES) -> str:
        code = new_code()
        atomic_write(self.path, json.dumps({"code": code, "expires": time.time() + minutes * 60,
                                            "failures": 0}).encode(), mode=0o600)
        return code

    def close(self) -> None:
        try:
            os.remove(self.path)
        except OSError:
            pass

    def current(self) -> dict | None:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return None
        if time.time() > float(d.get("expires", 0)) or int(d.get("failures", 0)) >= PAIR_TRIES:
            self.close()
            return None
        return d

    def begin(self) -> tuple[str | None, str | None]:
        """A pairing attempt starts: counted as a wrong try right away (a SPAKE2 run that does not
        end with the right confirmation is one guess). Returns (code, None) or (None, reason)."""
        d = self.current()
        if d is None:
            return None, "Kein Kopplungsfenster offen (python -m laserwerk.pi pair)"
        d["failures"] = int(d.get("failures", 0)) + 1
        atomic_write(self.path, json.dumps(d).encode(), mode=0o600)
        return d["code"], None

    def failed_reason(self) -> str:
        d = self.current()
        if d is None:
            return "Code falsch. Der Code ist jetzt verbraucht, bitte neu koppeln."
        return f"Code falsch (noch {PAIR_TRIES - int(d.get('failures', 0))} Versuche)"

    def try_code(self, check) -> str | None:
        """check(code) -> bool. Returns None on success, else the reason. Success and the
        third failure both use the code up."""
        d = self.current()
        if d is None:
            return "Kein Kopplungsfenster offen (python -m laserwerk.pi pair)"
        if check(d["code"]):
            self.close()
            return None
        d["failures"] = int(d.get("failures", 0)) + 1
        if d["failures"] >= PAIR_TRIES:
            self.close()
            return "Code falsch. Der Code ist jetzt verbraucht, bitte neu koppeln."
        atomic_write(self.path, json.dumps(d).encode(), mode=0o600)
        return f"Code falsch (noch {PAIR_TRIES - d['failures']} Versuche)"


# ------------------------------------------------------------------ certificate
def ensure_cert(folder: str, name: str = "laserwerk-pi") -> tuple[str, str]:
    """Self-signed certificate in folder (cert.pem, key.pem); made once.
    openssl (always on Raspberry Pi OS), else the cryptography package if present."""
    cert, key = os.path.join(folder, "cert.pem"), os.path.join(folder, "key.pem")
    if os.path.exists(cert) and os.path.exists(key):
        return cert, key
    os.makedirs(folder, exist_ok=True)
    exe = shutil.which("openssl")
    if exe:
        r = subprocess.run([exe, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                            "-nodes", "-keyout", key, "-out", cert, "-days", "3650", "-subj", f"/CN={name}"],
                           capture_output=True, text=True, timeout=60)
        if r.returncode == 0 and os.path.exists(cert):
            _private(key)
            return cert, key
    try:
        _cert_with_cryptography(cert, key, name)
    except ImportError:
        raise RuntimeError("Kein TLS-Zertifikat: weder openssl noch das Paket cryptography gefunden. "
                           "Zertifikat mit --cert/--key angeben.") from None
    _private(key)
    return cert, key


def _private(path: str) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _cert_with_cryptography(cert: str, key: str, name: str) -> None:
    import datetime as dt
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    k = ec.generate_private_key(ec.SECP256R1())
    subj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(subj).issuer_name(subj).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
         .not_valid_after(now + dt.timedelta(days=3650)).sign(k, hashes.SHA256()))
    atomic_write(key, k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    atomic_write(cert, c.public_bytes(serialization.Encoding.PEM))
