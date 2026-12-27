"""Local stream announcements only. No port scans, guessed camera paths or login attempts."""
from __future__ import annotations

from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from ipaddress import IPv4Address
import re
import select
import socket
import struct
from threading import Event
import time
from urllib.parse import urlsplit
from uuid import uuid4
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape


@dataclass
class Result:
    streams: dict[str, str] = field(default_factory=dict)
    locked: bool = False
    incomplete: bool = False


# DNS-SD, using a temporary local port for unicast replies (RFC 6762, section 6.7).
_SERVICES = ("_rtsp", "_mjpeg", "_http", "_https")
_MDNS = ("224.0.0.251", 5353)
_WSD = ("239.255.255.250", 3702)


def _question(labels, kind):
    q = b"".join(bytes([len(part)]) + part for part in labels) + b"\0"
    return struct.pack("!6H", 0, 0, 1, 0, 0, 0) + q + struct.pack("!HH", kind, 1)


def _name(data, pos):
    """Expand compressed DNS labels, limiting both pointer hops and name length."""
    labels, end, size = [], None, 0
    for _ in range(128):
        length = data[pos]
        pos += 1
        if not length:
            return tuple(labels), end or pos
        if length >= 192:
            end = end or pos + 1
            pos = ((length & 63) << 8) | data[pos]
            continue
        size += length + 1
        if length > 63 or size > 255:
            break
        labels.append(data[pos:pos + length])
        pos += length
    raise ValueError("DNS name")


def _records(data):
    _, flags, questions, answers, ns, extra = struct.unpack_from("!6H", data)
    if not flags & 0x8000 or flags & 15 or questions + answers + ns + extra > 128:
        return
    pos = 12
    for _ in range(questions):
        _, pos = _name(data, pos)
        pos += 4
    for _ in range(answers + ns + extra):
        key, pos = _name(data, pos)
        kind, cls, ttl, length = struct.unpack_from("!HHIH", data, pos)
        pos += 10
        end = pos + length
        if end > len(data):
            raise ValueError("DNS record")
        if ttl and cls & 0x7fff == 1:
            yield key, kind, pos, end
        pos = end


def local_uri(value, ip, schemes):
    """Do not follow a discovery reply to another host or import embedded login data."""
    try:
        url = urlsplit(value)
        if (url.scheme in schemes and url.hostname == ip and url.username is None
                and url.port != 0 and not url.fragment and "\\" not in value
                and all(32 < ord(c) < 127 for c in value)):
            return value
    except ValueError:
        pass
    return None


class Services:
    """Combine PTR, SRV and TXT records, even when sent in separate replies."""
    def __init__(self):
        self.instances = {}
        self.ports = {}
        self.attrs = {}

    def receive(self, data, ip):
        try:
            for labels, kind, pos, end in _records(data):
                if kind == 12:
                    target, after = _name(data, pos)
                    if after > end or target[1:] != labels:
                        continue
                    labels = target
                if len(labels) != 4 or labels[2:] != (b"_tcp", b"local"):
                    continue
                service = labels[1].decode("ascii").lower()
                if service not in _SERVICES:
                    continue
                key = ip, labels
                if kind == 12:
                    self.instances[key] = service
                elif kind == 33 and end - pos >= 7:
                    self.ports[key] = struct.unpack_from("!H", data, pos + 4)[0]
                elif kind == 16:
                    attrs = {}
                    while pos < end:
                        size = data[pos]
                        pos += 1
                        if pos + size > end:
                            return
                        k, _, v = data[pos:pos + size].partition(b"=")
                        attrs[k.lower()] = v.decode("utf-8", "replace")
                        pos += size
                    self.attrs[key] = attrs
        except (IndexError, ValueError, struct.error):
            return  # malformed or incomplete datagram

    def streams(self):
        found = {}
        for key, service in self.instances.items():
            ip, labels = key
            port = self.ports.get(key)
            if not port:
                continue
            attrs = self.attrs.get(key, {})
            path = attrs.get(b"path", "/")
            if not path.startswith("/"):
                path = "/" + path
            if path.startswith("//"):
                continue
            # Ordinary HTTP services (printers, admin pages, etc.) are not camera feeds.
            if service in ("_http", "_https") and not (
                    re.search(r"(?i)(?:\.mjpg|\.mjpeg|/mjpeg|/stream|/video_feed)(?:$|[?/.])|[?&]action=stream", path)
                    or "mjpeg" in attrs.get(b"type", "").lower()):
                continue
            scheme = {"_mjpeg": "http"}.get(service, service[1:])
            url = local_uri(f"{scheme}://{ip}:{port}{path}", ip, (scheme,))
            if url:
                found[url] = "".join(c for c in labels[0].decode("utf-8", "replace") if c.isprintable())[:48]
        return found


# ONVIF device discovery and the three read-only Media1 requests.
_SOAP = "http://www.w3.org/2003/05/soap-envelope"
_WSA = "http://schemas.xmlsoap.org/ws/2004/08/addressing"
_WSD_NS = "http://schemas.xmlsoap.org/ws/2005/04/discovery"
_DEVICE = "http://www.onvif.org/ver10/device/wsdl"
_MEDIA = "http://www.onvif.org/ver10/media/wsdl"


def _probe():
    return (f'<s:Envelope xmlns:s="{_SOAP}" xmlns:a="{_WSA}" xmlns:d="{_WSD_NS}" '
            'xmlns:n="http://www.onvif.org/ver10/network/wsdl"><s:Header>'
            f'<a:MessageID>urn:uuid:{uuid4()}</a:MessageID>'
            '<a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To>'
            f'<a:Action>{_WSD_NS}/Probe</a:Action></s:Header>'
            '<s:Body><d:Probe><d:Types>n:NetworkVideoTransmitter</d:Types></d:Probe></s:Body></s:Envelope>').encode()


def xml(data):
    if len(data) > 262144 or b"<!DOCTYPE" in data or b"<!ENTITY" in data or b"\0" in data:
        raise ValueError("XML")
    return ET.fromstring(data)


def onvif_devices(data, ip):
    root = xml(data)
    return [address for node in root.findall(".//{*}ProbeMatch/{*}XAddrs")
            for address in (node.text or "").split() if local_uri(address, ip, ("http", "https"))]


def _post(address, action, content, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    url = urlsplit(address)
    ns = _DEVICE if action == "GetCapabilities" else _MEDIA
    body = (f'<s:Envelope xmlns:s="{_SOAP}" xmlns:m="{ns}" xmlns:t="http://www.onvif.org/ver10/schema">'
            f'<s:Body><m:{action}>{content}</m:{action}></s:Body></s:Envelope>').encode()
    client = HTTPSConnection if url.scheme == "https" else HTTPConnection
    conn = client(url.hostname, url.port, timeout=min(.85, remaining))
    try:
        path = (url.path or "/") + ("?" + url.query if url.query else "")
        conn.request("POST", path, body, {"Content-Type": f'application/soap+xml; action="{ns}/{action}"'})
        with conn.getresponse() as response:
            if response.status in (401, 403):
                raise PermissionError
            root = xml(response.read(262145))
            if root.find(".//{*}Fault") is not None:
                if any("NotAuthorized" in t for t in root.itertext()):
                    raise PermissionError
                raise ValueError("SOAP")
            if response.status != 200:
                raise ValueError("HTTP")
            return root
    finally:
        conn.close()


def stream_uri(device, ip, deadline, stop):
    caps = _post(device, "GetCapabilities", "<m:Category>Media</m:Category>", deadline)
    media = next((m.findtext("{*}XAddr") for m in caps.iter() if m.tag.split("}")[-1] == "Media"), None)
    if not media or stop.is_set() or not local_uri(media, ip, ("http", "https")):
        return None
    profiles = _post(media, "GetProfiles", "", deadline)
    token = next((p.get("token") for p in profiles.iter() if p.tag.split("}")[-1] == "Profiles" and p.get("token")), None)
    if not token or stop.is_set():
        return None
    request = ('<m:StreamSetup><t:Stream>RTP-Unicast</t:Stream><t:Transport>'
               '<t:Protocol>RTSP</t:Protocol></t:Transport></m:StreamSetup>'
               f'<m:ProfileToken>{escape(token)}</m:ProfileToken>')
    reply = _post(media, "GetStreamUri", request, deadline)
    return local_uri(reply.findtext(".//{*}Uri", ""), ip, ("rtsp",))


def _announcements(links, stop, result):
    services, devices = Services(), {}
    sockets = {}
    deadline = time.monotonic() + 2.2
    try:
        for host, network in links[:8]:
            if stop.is_set():
                break
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sockets[sock] = network
                sock.bind((host, 0))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(host))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
                sock.sendto(_probe(), _WSD)
                for service in _SERVICES:
                    sock.sendto(_question((service.encode(), b"_tcp", b"local"), 12), _MDNS)
            except OSError:
                result.incomplete = True
        asked = set()
        for _ in range(256):
            if not sockets or stop.is_set() or time.monotonic() >= deadline:
                break
            ready, _, _ = select.select(list(sockets), [], [], .1)
            for sock in ready:
                try:
                    packet, (ip, port) = sock.recvfrom(16384)
                    addr = IPv4Address(ip)
                    if addr not in sockets[sock] or addr.is_multicast or addr.is_unspecified:
                        continue
                    if port == _MDNS[1]:
                        services.receive(packet, ip)
                        for key in services.instances:
                            if key[0] != ip or key in asked or len(asked) >= 32:
                                continue
                            asked.add(key)
                            for records, kind in ((services.ports, 33), (services.attrs, 16)):
                                if key not in records:
                                    sock.sendto(_question(key[1], kind), _MDNS)
                    elif port == _WSD[1] or packet.lstrip().startswith(b"<"):
                        for device in onvif_devices(packet, ip):
                            devices.setdefault(ip, device)
                except (ValueError, ET.ParseError, OSError):
                    continue
    finally:
        for sock in sockets:
            sock.close()
    result.streams.update(services.streams())
    return devices


def discover(links, stop: Event) -> Result:
    """One bounded search per user request, restricted to machines on the local links."""
    result = Result(incomplete=not links)
    devices = _announcements(links, stop, result)
    deadline = time.monotonic() + 3
    for ip, device in devices.items():
        if stop.is_set() or time.monotonic() >= deadline:
            result.incomplete = True
            break
        if any(urlsplit(url).hostname == ip and url.startswith("rtsp:") for url in result.streams):
            continue
        try:
            url = stream_uri(device, ip, deadline, stop)
            if url:
                result.streams.setdefault(url, ip)
            else:
                result.incomplete = True
        except PermissionError:
            result.locked = True
        except (OSError, ValueError, HTTPException, ET.ParseError):
            result.incomplete = True
    return result
