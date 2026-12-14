"""One public page per request. Validate all addresses, pin the socket, retain SNI."""

import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

AGENT = "KnowledgeLab"
FORBIDDEN_V6 = [
    ipaddress.ip_network(net)
    for net in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32")
]


def canonical(url: str) -> str:
    if len(url) > 1800 or re.search(r"[\x00-\x20\\\x7f]", url):
        raise ValueError
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
    if (
        parts.scheme not in ("https", "http")
        or parts.username is not None
        or parts.port not in (None, 443 if parts.scheme == "https" else 80)
        or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z0-9-]+", host)
        or host.endswith((".local", ".localhost", ".internal", ".home.arpa"))
    ):
        raise ValueError
    path = quote(parts.path or "/", safe="/%~!$&'()*+,;=:@-")
    query = quote(parts.query, safe="/?%~!$&'()*+,;=:@-")
    clean = urlunsplit((parts.scheme, host, path, query, ""))
    if len(clean) > 1800:
        raise ValueError
    return clean


def public_ip(host: str, port: int):
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for _, _, _, _, address in addresses:
        ip = ipaddress.ip_address(address[0])
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_loopback
            or ip.is_link_local
            or (ip.version == 6 and (ip.ipv4_mapped or any(ip in net for net in FORBIDDEN_V6)))
        ):
            raise ValueError
    return addresses[0]


class PinnedConnection(http.client.HTTPConnection):
    def connect(self):
        family, kind, proto, _, address = public_ip(self.host, self.port)
        self.sock = socket.socket(family, kind, proto)
        self.sock.settimeout(self.timeout)
        self.sock.connect(address)
        if self.port == 443:
            self.sock = ssl.create_default_context().wrap_socket(
                self.sock, server_hostname=self.host
            )


def request(url: str, limit: int):
    parts = urlsplit(url)
    conn = PinnedConnection(parts.hostname, 443 if parts.scheme == "https" else 80, timeout=5)
    try:
        conn.request(
            "GET",
            parts.path + ("?" + parts.query if parts.query else ""),
            headers={
                "User-Agent": AGENT + "/1.0",
                "Accept-Encoding": "identity",
                "Connection": "close",
            },
        )
        with conn.getresponse() as result:
            if result.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError
            data = result.read(limit + 1)
            if len(data) > limit:
                raise ValueError
            return result.status, result.headers, data
    finally:
        conn.close()


def fetch(url: str) -> dict:
    url = canonical(url)
    for _ in range(4):
        code, _, data = request(urljoin(url, "/robots.txt"), 512_000)
        if code == 200:
            rules = RobotFileParser()
            rules.parse(data.decode("utf-8-sig", "replace").splitlines())
            if (
                not rules.can_fetch(AGENT, url)
                or rules.crawl_delay(AGENT)
                or rules.request_rate(AGENT)
            ):
                return {"error": "站点采集规则限制访问，已停止"}
        elif code not in (404, 410):
            return {"error": "无法确认网站采集规则，已停止"}
        code, headers, data = request(url, 2_000_000)
        if code in (301, 302, 303, 307, 308):
            target = canonical(urljoin(url, headers["Location"]))
            if urlsplit(target).hostname != urlsplit(url).hostname or (
                url.startswith("https:") and not target.startswith("https:")
            ):
                return {"error": "网页跳转至其他主机或不安全协议，请直接提供目标公开地址"}
            url = target
            continue
        if code != 200 or headers.get_content_type() != "text/html":
            return {"error": "网页不可公开读取或不属于 HTML 页面"}
        return {"url": url, "html": data.hex()}
    return {"error": "网页跳转次数过多"}


if __name__ == "__main__":
    try:
        print(json.dumps(fetch(sys.stdin.buffer.read().decode())))
    except Exception:
        print(json.dumps({"error": "请检查公网地址、网络连接、证书及页面大小（上限 2 MB）"}))
