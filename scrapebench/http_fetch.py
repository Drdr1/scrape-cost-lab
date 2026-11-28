"""A real conditional HTTP fetcher (stdlib only).

Remembers each URL's ETag / Last-Modified and sends If-None-Match / If-Modified-Since, so an
unchanged page costs a headers-only 304 instead of the full body. Counts bytes on the wire
(status line + headers + body) the way a metered proxy would bill them.
"""

from __future__ import annotations

import http.client
import urllib.parse
from dataclasses import dataclass, field


@dataclass
class FetchResult:
    status: int
    body: bytes
    wire_bytes: int
    changed: bool


@dataclass
class ConditionalFetcher:
    user_agent: str = "scrape-cost-lab/1.0 (+contact: ops@example.com)"
    timeout_s: float = 10.0
    validators: dict[str, dict[str, str]] = field(default_factory=dict)
    cache: dict[str, bytes] = field(default_factory=dict)
    total_wire_bytes: int = 0

    def get(self, url: str) -> FetchResult:
        u = urllib.parse.urlsplit(url)
        conn_cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(u.hostname, u.port, timeout=self.timeout_s)
        path = u.path or "/"
        if u.query:
            path += "?" + u.query
        headers = {"User-Agent": self.user_agent, "Accept-Encoding": "identity"}
        v = self.validators.get(url, {})
        if "etag" in v:
            headers["If-None-Match"] = v["etag"]
        if "last_modified" in v:
            headers["If-Modified-Since"] = v["last_modified"]
        try:
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            body = resp.read()
            header_bytes = len(f"HTTP/1.1 {resp.status} {resp.reason}\r\n") + sum(
                len(k) + len(val) + 4 for k, val in resp.getheaders()
            ) + 2
        finally:
            conn.close()

        wire = header_bytes + len(body)
        self.total_wire_bytes += wire
        if resp.status == 304:
            return FetchResult(304, self.cache.get(url, b""), wire, changed=False)

        new_v = {}
        if resp.getheader("ETag"):
            new_v["etag"] = resp.getheader("ETag")
        if resp.getheader("Last-Modified"):
            new_v["last_modified"] = resp.getheader("Last-Modified")
        changed = self.cache.get(url) != body
        if resp.status == 200:
            self.validators[url] = new_v
            self.cache[url] = body
        return FetchResult(resp.status, body, wire, changed=changed)
