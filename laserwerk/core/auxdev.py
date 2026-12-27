"""Extra devices (stage 13.5): rules "on start / end / pause / error -> action".

Action kinds: gcode (sent to the controller, e.g. M8 for the fan), macro (a macro of
the Macros panel by name), url (an address in the home network, e.g. a Home Assistant
webhook; only http/https). A delay in seconds runs the action later, e.g. the
extraction keeps running 60 s after the end; a new start cancels pending actions."""
from __future__ import annotations

import threading
from dataclasses import asdict, dataclass

from ..grbl.firmware import GrblError, refuse_outgoing

EVENTS = {"start": "Start", "end": "Ende", "pause": "Pause", "resume": "Weiter nach Pause",
          "abort": "Abbruch (Stop)", "error": "Fehler / Alarm"}
KINDS = {"gcode": "G-Code", "macro": "Makro", "url": "Adresse aufrufen (http)"}
# while a job runs (paused or not) the controller takes no G-code from outside the job:
# for these events only an address works
URL_ONLY_EVENTS = ("pause", "resume")


def rule_problems(rules) -> list[str]:
    """Rules that can never work (shown before the device settings are stored)."""
    out = []
    for i, r in enumerate(rules, 1):
        d = r if isinstance(r, dict) else asdict(r)
        if d.get("enabled", True) and d.get("event") in URL_ONLY_EVENTS and d.get("kind") in ("gcode", "macro"):
            out.append(f"Regel {i}: {EVENTS[d['event']]} mit {KINDS[d['kind']]} kann nicht wirken – während "
                       "eines Auftrags nimmt die Steuerung keinen fremden G-Code an. Für Pause eine Adresse nehmen.")
        elif d.get("enabled", True) and d.get("kind") == "gcode":
            try:
                refuse_outgoing(str(d.get("value", "")).splitlines())
            except GrblError as e:          # as a whole: with it the extraction would stay off
                out.append(f"Regel {i} ({EVENTS.get(d.get('event'), '')}) wird nicht ausgeführt. {e}")
    return out


@dataclass
class AuxRule:
    event: str = "start"
    kind: str = "gcode"
    value: str = "M8"
    delay: float = 0.0
    enabled: bool = True

    def to_dict(self):
        return asdict(self)


def rules_of(dev) -> list[AuxRule]:
    out = []
    for d in getattr(dev, "aux_rules", []) or []:
        try:
            out.append(AuxRule(**{k: v for k, v in d.items() if k in AuxRule.__dataclass_fields__}))
        except TypeError:
            pass
    return out


HOME_SUFFIXES = (".local", ".lan", ".home", ".internal", ".fritz.box", ".home.arpa")


def split_method(value: str) -> tuple[str, str]:
    """'POST http://…' -> ('POST', 'http://…'); without a method word GET."""
    parts = value.strip().split(None, 1)
    if len(parts) == 2 and parts[0].upper() in ("GET", "POST", "PUT"):
        return parts[0].upper(), parts[1].strip()
    return "GET", value.strip()


def _home_ip(ip) -> bool:
    """Own network only: RFC 1918, loopback, link-local (IPv4); loopback, unique local
    fc00::/7, link-local fe80::/10 (IPv6). Python's is_private is wider (documentation
    nets, 6to4 2002::/16 ...), so the nets are listed here."""
    import ipaddress
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return _home_ip(ip.ipv4_mapped)
        return ip.is_loopback or ip in ipaddress.ip_network("fc00::/7") or ip in ipaddress.ip_network("fe80::/10")
    return any(ip in ipaddress.ip_network(n) for n in
               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16"))


def _numeric_ipv4(host: str):
    """IPv4 in every form a resolver accepts (inet_aton): 134744072, 0x08080808, 010.0.0.1,
    10.1 (short) ... Returns an IPv4Address, False for a numeric-looking host that is no valid
    address, None for a real name."""
    import ipaddress
    import re
    parts = host.split(".")
    if parts and parts[-1] == "":
        parts = parts[:-1]                      # trailing dot
    if not parts or not re.fullmatch(r"(0x[0-9a-f]*|\d+)", parts[-1]):
        return None                             # last label not numeric: a host name
    vals = []
    for p in parts:
        if re.fullmatch(r"0x[0-9a-f]*", p):
            vals.append(int(p[2:] or "0", 16))
        elif re.fullmatch(r"0[0-7]*", p):
            vals.append(int(p, 8))
        elif re.fullmatch(r"[1-9]\d*", p):
            vals.append(int(p))
        else:
            return False
    if len(vals) > 4 or any(v > 255 for v in vals[:-1]) or vals[-1] >= 256 ** (5 - len(vals)):
        return False
    n = 0
    for v in vals[:-1]:
        n = n * 256 + v
    n = n * 256 ** (5 - len(vals)) + vals[-1]
    return ipaddress.IPv4Address(n)


def _host_ip(host: str):
    """IP address written in the host (any notation), None for a name, False if invalid."""
    import ipaddress
    try:
        return ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return _numeric_ipv4(host)


def is_home_address(url: str) -> bool:
    """First check on the written address: private / loopback / link-local IPs (also written
    as a number, hex or octal), or a host name without a dot or with a home-network ending
    (homeassistant.local, fritz.box ...). call_url also checks where a name resolves to."""
    from urllib.parse import urlsplit
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    ip = _host_ip(host)
    if ip is False:
        return False
    if ip is not None:
        return _home_ip(ip)
    return "." not in host.rstrip(".") or host.rstrip(".").endswith(HOME_SUFFIXES) or host == "fritz.box"


def resolve_home(host: str, port: int, resolver=None) -> list:
    """Resolve a host and allow it only if EVERY address is in the own network (a name
    without a dot can reach outside through the DNS suffix). Returns getaddrinfo entries."""
    import ipaddress
    import socket
    resolver = resolver or socket.getaddrinfo
    ip = _host_ip(host)
    if ip is False:
        raise ValueError(f"{host}: keine gültige Adresse")
    if ip is not None:                          # connect to the address as checked, never re-parsed
        host = str(ip)
    try:
        infos = resolver(host, port, 0, socket.SOCK_STREAM)
    except OSError as e:
        raise ValueError(f"{host} lässt sich nicht auflösen: {e}") from e
    if not infos:
        raise ValueError(f"{host} lässt sich nicht auflösen")
    for info in infos:
        addr = info[4][0]
        if not _home_ip(ipaddress.ip_address(str(addr).split("%", 1)[0])):
            raise ValueError(f"{host} zeigt auf {addr}: nicht im eigenen Netz")
    return infos


def call_url(url: str, timeout: float = 5.0, resolver=None) -> int:
    """Call an address of a rule. 'POST http://…' or 'PUT http://…' for webhooks that take
    no GET (Home Assistant). Only http/https and only in the own network: the name is
    resolved and every address checked, the connection goes to a checked address, and a
    redirect is not followed (its status is returned)."""
    import http.client
    import socket
    from urllib.parse import urlsplit
    method, url = split_method(url)
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("Nur http- oder https-Adressen")
    if not is_home_address(url):
        raise ValueError("Nur Adressen im eigenen Netz (z. B. 192.168.x.x, homeassistant.local)")
    u = urlsplit(url)
    https = u.scheme.lower() == "https"
    port = u.port or (443 if https else 80)
    infos = resolve_home(u.hostname, port, resolver)

    def connect(_address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
        err = None
        for fam, typ, proto, _, sa in infos:
            sock = socket.socket(fam, typ, proto)
            try:
                if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                    sock.settimeout(timeout)
                sock.connect(sa)
                return sock
            except OSError as e:
                err = e
                sock.close()
        raise err or OSError("keine Verbindung")

    cls = http.client.HTTPSConnection if https else http.client.HTTPConnection
    conn = cls(u.hostname, port, timeout=timeout)
    conn._create_connection = connect           # only to the addresses checked above
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    try:
        conn.request(method, path, body=b"" if method in ("POST", "PUT") else None)
        r = conn.getresponse()
        r.read()
        if 300 <= r.status < 400:
            raise ValueError(f"Weiterleitung ({r.status}) nach {r.getheader('Location', '?')} "
                             "wird nicht verfolgt")
        if r.status >= 400:
            raise ValueError(f"Antwort {r.status} {r.reason}")
        return r.status
    finally:
        conn.close()


OFF_EVENTS = ("end", "abort", "error")
AROUND_START = ("start", *OFF_EVENTS)                   # rules that may run before the yes, or after a no
FIXED_LINES = ("M7", "M8", "M9")                        # the only lines they may send to the laser


def start_refused(rules) -> str:
    """The value of the first rule around a start that could do more than switch the extraction, else "". Whole lines
    are compared: no comment and no second word. What a macro holds can change, so none at all. Addresses do not go to
    the laser."""
    for r in rules:
        if not r.enabled or r.event not in AROUND_START or r.kind == "url":
            continue
        lines = [x.strip().upper() for x in str(r.value).splitlines() if x.strip()]
        if r.kind != "gcode" or any(x not in FIXED_LINES for x in lines):
            return str(r.value).strip() or r.kind
    return ""


def _counts(r: AuxRule) -> bool:
    """A start waits for it and needs it to work: a rule for the laser, and every rule of the start, an address too."""
    return r.kind != "url" or r.event == "start"


class AuxRunner:
    def __init__(self, send_gcode, run_macro, log=print, on_fail=None, check=None):
        self.send_gcode, self.run_macro, self.log = send_gcode, run_macro, log
        self.on_fail = on_fail
        self.check = check
        self.failed = 0

        self._sending = 0
        self._offs = 0
        self._lock = threading.Lock()
        self._urls: list[AuxRule] = []     # first item belongs to the single worker
        self._timers: list[threading.Timer] = []
        self._pending: dict[threading.Timer, "AuxRule"] = {}

    def cancel(self):
        self._take_all()

    def _take_all(self) -> list[AuxRule]:
        """Every waiting rule, taken out in one step with the end of its timer: it runs no more by itself."""
        with self._lock:
            waiting = list(self._pending.values())
            for t in self._timers:
                t.cancel()
            self._timers, self._pending = [], {}
        return waiting

    def _drop_starts(self) -> None:
        """Before anything is switched off: a start rule that still waits would switch it on again afterwards, and nothing
        would switch it off. It counts as failed: should another start wait for it, that one does not begin without it."""
        with self._lock:
            for i in range(len(self._urls) - 1, 0, -1):
                if self._urls[i].event == "start":
                    self._urls.pop(i)
                    self._sending -= 1
                    self.failed += 1
            for t, r in list(self._pending.items()):
                if r.event == "start":
                    t.cancel()
                    del self._pending[t]
                    self._timers.remove(t)
                    self.failed += _counts(r)

    def busy(self) -> bool:
        """A rule that counts is under way, or one with a delay is still to come."""
        with self._lock:
            return self._sending > 0 or any(_counts(r) for r in self._pending.values())

    def turning_off(self) -> bool:
        """What ends a job has begun and is not over: it can not be taken back and would hit the next one."""
        with self._lock:
            return self._offs > 0

    def flush(self) -> int:
        """Run every waiting action now (closing, disconnecting): the extraction is switched off now instead of never.
        And on: a file on the SD card runs on by itself without the line, nobody here knows of it."""
        waiting = self._take_all()
        for r in waiting:
            self._run(r)
        return len(waiting)

    def fire(self, event: str, rules: list[AuxRule]) -> int:
        if event == "start":
            self.cancel()                   # a new job: pending after-run actions are dropped
        elif event not in URL_ONLY_EVENTS:
            self._drop_starts()
        if event == "abort" and not any(r.enabled and r.event == "abort" for r in rules):
            event = "end"                   # no own rule for Stop: like the end (extraction off, after-run)
        if event == "error" and not any(r.enabled and r.event == "error" for r in rules):
            # no own rule for errors/alarms: like Stop, else like the end - extra devices go off safely
            event = "abort" if any(r.enabled and r.event == "abort" for r in rules) else "end"
        n = 0
        for r in rules:
            if not r.enabled or r.event != event:
                continue
            if r.event in URL_ONLY_EVENTS and r.kind != "url":
                self.log(f"Zusatzgerät ({EVENTS[r.event]}): {KINDS.get(r.kind, r.kind)} {r.value} übersprungen "
                         "(während eines Auftrags geht nur eine Adresse)")
                continue
            n += 1
            if r.delay > 0:
                t = threading.Timer(r.delay, self._run_timer, (r,))
                t.daemon = True
                try:
                    with self._lock:            # noted and started in one step: _take_all() finds all of it or nothing
                        t.start()               # raises without a thread: then nothing is noted
                        self._timers.append(t)
                        self._pending[t] = r
                except RuntimeError as e:
                    self._did_not(r, e)
            else:
                self._run(r)
        return n

    def _run_timer(self, r):
        self._run(r, threading.current_thread())

    def _run(self, r: AuxRule, timer=None):
        with self._lock:                    # from "still to come" to "sending" in one step: busy() misses nothing
            if timer is not None and self._pending.pop(timer, None) is None:
                return                      # taken out at the last moment
            self._sending += _counts(r)
            self._offs += r.event in OFF_EVENTS
            if r.kind == "url":
                # Register the order while claiming a timer. An end request already
                # in flight cannot be recalled or overtaken by the next start.
                self._urls.append(r)
                if len(self._urls) > 1:
                    return
                try:
                    threading.Thread(target=self._drain_urls, daemon=True, name="aux-address").start()
                    return
                except RuntimeError as err:
                    self._urls.pop()
                    self._offs -= r.event in OFF_EVENTS
                    self._sending -= _counts(r)
                    failed = err
        if r.kind == "url":
            self._did_not(r, failed)
            return
        try:
            self._do(r)
        finally:
            self._over(r)

    def _over(self, r: AuxRule) -> None:
        with self._lock:
            self._sending -= _counts(r)
            self._offs -= r.event in OFF_EVENTS

    def _did_not(self, r: AuxRule, why) -> None:
        self.failed += _counts(r)
        self._fail(f"Zusatzgerät: {r.value} fehlgeschlagen: {why}")

    def _do(self, r: AuxRule) -> None:
        try:
            if r.kind == "gcode":
                lines = [x.strip() for x in r.value.splitlines() if x.strip()]
                for line in lines:
                    self.send_gcode(line)
            elif r.kind == "macro":
                self.run_macro(r.value)
            self.log(f"Zusatzgerät ({EVENTS.get(r.event, r.event)}): {KINDS.get(r.kind, r.kind)} {r.value}")
        except Exception as e:
            self._did_not(r, e)

    def _drain_urls(self):
        while True:
            with self._lock:
                rule = self._urls[0]
            try:
                self._url(rule)
            finally:
                with self._lock:
                    self._urls.pop(0)
                    more = bool(self._urls)
            if not more:
                return

    def _fail(self, text):
        self.log(text)
        if self.on_fail:
            try:
                self.on_fail(text)
            except Exception:  # noqa: BLE001 - reporting must never stop the rules
                pass

    def _url(self, r: AuxRule):
        try:
            call_url(r.value)
        except Exception as e:
            self.failed += _counts(r)
            self._fail(f"Zusatzgerät: {r.value} nicht erreichbar: {e}")
        finally:
            self._over(r)
