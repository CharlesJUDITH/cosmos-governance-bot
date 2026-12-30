"""Read-only HTTP API exposing Cosmos governance proposals as JSON."""
import argparse
import json
import re
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import queries

CACHE_SECONDS = 60
CACHE_MAX_ENTRIES = 1000


class Cache:
    """Keep results for a minute, so that API traffic is not forwarded to the chains' endpoints."""

    def __init__(self):
        self.entries = {}
        self.lock = threading.Lock()

    def get(self, key, compute):
        with self.lock:
            expiry, value = self.entries.get(key, (0, None))
        if time.monotonic() < expiry:
            return value
        value = compute()
        with self.lock:
            if len(self.entries) >= CACHE_MAX_ENTRIES:
                self.entries.clear()
            self.entries[key] = (time.monotonic() + CACHE_SECONDS, value)
        return value


cache = Cache()


def route(target):
    """Return the HTTP status and the JSON body for a request target."""
    url = urlsplit(target)
    path = url.path.rstrip("/")
    if path == "/health":
        return 200, {"status": "ok"}
    if path == "/chains":
        return 200, {"chains": list(queries.load_chains())}
    if path == "/proposals":
        chain = parse_qs(url.query, keep_blank_values=True).get("chain", [None])[0]
        result = cache.get(("active", chain), lambda: queries.list_active_proposals(chain))
        if chain is not None and result["errors"]:
            return 502, {"error": f"Could not read {chain}: {result['errors'][chain]}"}
        return 200, result
    match = re.fullmatch(r"/proposals/([\w-]+)/([1-9][0-9]{0,18})", path)
    if match:
        chain, proposal_id = match[1], int(match[2])
        return 200, cache.get((chain, proposal_id), lambda: queries.get_proposal(chain, proposal_id))
    return 404, {"error": "Not found. Try /chains, /proposals or /proposals/<chain>/<id>"}


class Handler(BaseHTTPRequestHandler):
    timeout = 30  # Drop clients that do not send their request

    def do_GET(self):
        try:
            status, body = route(self.path)
        except queries.NotFoundError as e:
            status, body = 404, {"error": str(e)}
        except queries.UpstreamError as e:
            status, body = 502, {"error": str(e)}
        except Exception as e:
            self.log_error("Unexpected error: %r", e)
            status, body = 500, {"error": "Internal error"}
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: %(default)s)")
    parser.add_argument("--port", type=int, default=8000, help="port to listen on (default: %(default)s)")
    args = parser.parse_args()

    # Stop on SIGTERM too: it is ignored by default when running as PID 1 in a container
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"Listening on http://{args.host}:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
