import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

import requests

from cosmos_governance import api, chains

CHAINS = {
    "good": chains.Chain("good", "https://good", "https://explorer/{id}"),
    "bad": chains.Chain("bad", "https://bad?key=secret", None),
}
ACTIVE = {"id": "7", "title": "Fund it", "status": "PROPOSAL_STATUS_VOTING_PERIOD"}


def fake_gov_get(endpoint, path, params=None):
    response = requests.Response()
    if endpoint == CHAINS["bad"].rest:
        response.status_code = 403
        raise requests.HTTPError(f"403 for {endpoint}", response=response)
    replies = {
        "proposals": {"proposals": [ACTIVE]},
        "proposals/7": {"proposal": ACTIVE},
        "proposals/7/tally": {"tally": {"yes_count": "5"}},
    }
    if path not in replies:
        response.status_code = 404
        raise requests.HTTPError("not found", response=response)
    return replies[path]


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.gov_get = mock.Mock(side_effect=fake_gov_get)
        for target, name, fake in (
            (chains, "gov_get", self.gov_get),
            (chains, "load_chains", lambda _: CHAINS),
            (api, "cache", api.Cache()),
            (api.Handler, "log_message", lambda *_: None),
        ):
            patcher = mock.patch.object(target, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def get(self, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.server.server_port}{path}") as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.load(e)

    def test_health_and_chains(self):
        self.assertEqual(self.get("/health"), (200, {"status": "ok"}))
        self.assertEqual(self.get("/chains"), (200, {"chains": ["good", "bad"]}))

    def test_proposals_of_all_chains(self):
        status, body = self.get("/proposals")
        self.assertEqual(status, 200)
        self.assertEqual([p["title"] for p in body["proposals"]], ["Fund it"])
        self.assertEqual(body["errors"], {"bad": "HTTP 403"})  # Without the endpoint and its key

    def test_proposals_of_one_chain(self):
        self.assertEqual(self.get("/proposals?chain=good")[1]["errors"], {})
        self.assertEqual(self.get("/proposals?chain=bad"), (502, {"error": "Could not read bad: HTTP 403"}))
        self.assertEqual(self.get("/proposals?chain=nope")[0], 404)
        self.assertEqual(self.get("/proposals?chain=")[0], 404)

    def test_one_proposal(self):
        status, body = self.get("/proposals/good/7")
        self.assertEqual((status, body["tally"]), (200, {"yes_count": "5"}))
        self.assertEqual(self.get("/proposals/bad/7")[0], 502)
        for path in ("/proposals/good/99", "/proposals/nope/7", "/proposals/good/0", "/proposals/good/x", "/"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path)[0], 404)

    def test_results_are_cached(self):
        self.assertEqual(self.get("/proposals?chain=good"), self.get("/proposals?chain=good"))
        self.assertEqual(self.gov_get.call_count, 1)

    def test_unexpected_errors_are_hidden(self):
        self.gov_get.side_effect = RuntimeError("secret")
        self.assertEqual(self.get("/proposals/good/7"), (500, {"error": "Internal error"}))


if __name__ == "__main__":
    unittest.main()
