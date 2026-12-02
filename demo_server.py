"""Offline demo web: serves the fictional sites in examples/demo_sites as an HTTP proxy.

Point HTTP_PROXY at it and http://acme-fans.example/ etc. are answered locally, with no DNS or
internet access. Unknown hosts get 502 (a "website down" case) and HTTPS CONNECT is refused.

    python demo_server.py [--port 8899] [--sites examples/demo_sites]
"""
import argparse, os, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
TYPES = {".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8"}


def make_handler(sites):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_CONNECT(self):
            self.send_error(502, "demo proxy serves plain http only")

        def do_GET(self):
            u = urlparse(self.path)
            host = (u.hostname or self.headers.get("Host", "").split(":")[0]).lower()
            host = host[4:] if host.startswith("www.") else host
            root = os.path.join(sites, host)
            if not host or not os.path.isdir(root):
                self.send_error(502, "unknown demo host")
                return
            rel = (u.path or "/").lstrip("/") or "index.html"
            path = os.path.normpath(os.path.join(root, rel))
            if not path.startswith(os.path.normpath(root)) or not os.path.isfile(path):
                self.send_error(404)
                return
            with open(path, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", TYPES.get(os.path.splitext(path)[1], "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return Handler


def start(port=0, sites=os.path.join(HERE, "examples", "demo_sites")):
    """Start in a background thread; returns (server, proxy_url)."""
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(sites))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--sites", default=os.path.join(HERE, "examples", "demo_sites"))
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(a.sites))
    print(f"demo proxy on http://127.0.0.1:{srv.server_address[1]}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
