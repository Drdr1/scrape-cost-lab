import csv
import threading
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from scrapebench.audit import audit, read_log, render_markdown
from scrapebench.cli import bench, main
from scrapebench.http_fetch import ConditionalFetcher

SCENARIO = Path(__file__).parent.parent / "scenarios" / "marketplace.json"


@pytest.fixture(scope="module")
def baseline_log(tmp_path_factory):
    out = tmp_path_factory.mktemp("bench")
    bench(str(SCENARIO), str(out))
    return out / "baseline_requests.csv"


def test_audit_finds_the_known_waste(baseline_log):
    result = audit(read_log(baseline_log))
    titles = " | ".join(f.title for f in result["findings"])
    assert "Full browser page loads" in titles
    assert "identical to the previous fetch" in titles
    assert "retries" in titles.lower()
    assert result["findings"] == sorted(result["findings"], key=lambda f: f.impact_usd, reverse=True)
    # the baseline routes everything through residential
    assert set(result["tiers"]) == {"residential"}
    md = render_markdown(result)
    assert md.startswith("# Scraper cost audit")


def test_audit_prices_logs_without_a_usd_column(tmp_path):
    log = tmp_path / "log.csv"
    with open(log, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts", "source", "tier", "payload", "status", "bytes", "attempt", "content_hash"])
        gb = 1024**3
        w.writerow([0, "a", "residential", "html", 200, gb, 0, "h1"])
        w.writerow([60, "a", "residential", "html", 200, gb, 0, "h1"])  # unchanged download
        w.writerow([120, "b", "datacenter", "html", 403, gb, 0, ""])
        w.writerow([121, "b", "datacenter", "html", 200, gb, 1, "x"])
    result = audit(read_log(log, {"residential": 4.0, "datacenter": 0.5}))
    assert result["total_usd"] == 9.0
    unchanged = [f for f in result["findings"] if "identical" in f.title]
    assert unchanged and unchanged[0].impact_usd == 4.0
    with pytest.raises(ValueError):
        read_log(log)  # no usd column and no prices


def test_cli_audit(baseline_log, tmp_path, capsys):
    out = tmp_path / "AUDIT.md"
    assert main(["audit", str(baseline_log), "--out", str(out)]) == 0
    assert out.read_text().startswith("# Scraper cost audit")


class _Page(BaseHTTPRequestHandler):
    version = 1
    body = b"<html>" + b"x" * 50_000 + b"</html>"

    def do_GET(self):
        etag = f'"v{_Page.version}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("ETag", etag)
        self.send_header("Last-Modified", formatdate(usegmt=True))
        self.send_header("Content-Length", str(len(_Page.body)))
        self.end_headers()
        self.wfile.write(_Page.body)

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/listing"
    srv.shutdown()


def test_real_conditional_requests_save_bytes(server):
    _Page.version = 1
    f = ConditionalFetcher()
    first = f.get(server)
    assert first.status == 200 and first.changed and first.wire_bytes > 50_000

    again = f.get(server)
    assert again.status == 304 and not again.changed
    assert again.wire_bytes < 300, "an unchanged page should cost headers only"
    assert again.body == first.body, "the cached copy is still available"

    _Page.version = 2
    _Page.body = b"<html>" + b"y" * 50_000 + b"</html>"
    changed = f.get(server)
    assert changed.status == 200 and changed.changed
    assert f.total_wire_bytes == first.wire_bytes + again.wire_bytes + changed.wire_bytes
