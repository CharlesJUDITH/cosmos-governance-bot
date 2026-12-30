import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import app


class FakeServer(BaseHTTPRequestHandler):
    """Plays the chains' REST APIs, the Slack webhook and the Telegram API."""

    routes = {}
    slack_status = 200
    telegram_status = 200
    posts = []  # (path, JSON body)

    def reply(self, status, body):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        status, body = self.routes.get(self.path.split("?")[0], (404, "{}"))
        self.reply(status, body if isinstance(body, str) else json.dumps(body))

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.posts.append((self.path, json.loads(body)))
        self.reply(self.slack_status if self.path == "/slack" else self.telegram_status, "ok")

    def log_message(self, *args):
        pass


V1 = {"id": "7", "title": "Fund <!channel> & co", "voting_end_time": "2027-01-02T14:33:54.8Z"}
V1BETA1 = {"proposal_id": "3", "content": {"title": "Old style"}}


class TitleTest(unittest.TestCase):
    def test_all_formats(self):
        cases = [
            ({"title": "A"}, "A"),
            ({"title": "", "messages": [{"content": {"title": "B"}}]}, "B"),
            ({"content": {"title": "C"}}, "C"),
            ({"messages": [], "metadata": '{"title": "D"}'}, "D"),
            ({"messages": [{"content": "not a dict"}], "metadata": "ipfs://x"}, "No title available"),
            ({"messages": None, "metadata": "[]"}, "No title available"),
        ]
        for proposal, expected in cases:
            with self.subTest(proposal=proposal):
                self.assertEqual(app.proposal_title(proposal), expected)


CHAIN = app.Chain("one", "https://rest", "https://explorer/gov/{id}")


class FormatTest(unittest.TestCase):
    def test_links_are_optional(self):
        for format_active in (app.format_terminal, app.format_slack, app.format_telegram):
            with self.subTest(format=format_active.__name__):
                self.assertIn("https://explorer/gov/7", str(format_active([(CHAIN, V1)])))
                without = str(format_active([(CHAIN._replace(proposal_url=None), V1)]))
                self.assertIn("Fund", without)
                self.assertNotIn("http", without)
                self.assertNotIn("None", without)

    def test_telegram_messages_fit_the_limit(self):
        proposals = [{"id": str(i), "title": "\U0001f680&" * 500} for i in range(30)]
        messages = app.format_telegram([(CHAIN, proposal) for proposal in proposals * 2])
        self.assertGreater(len(messages), 1)
        for message in messages:
            self.assertLessEqual(len(message.encode("utf-16-le")) // 2, 4096)
            self.assertEqual(message.count("<a "), message.count("</a>"))
        self.assertEqual("".join(messages).count("<a "), 60)

    def test_titles_cannot_control_the_terminal(self):
        text = app.format_terminal([(CHAIN, {"id": "1", "title": "a\x1b[2J\nb"})])
        self.assertIn("#1  a [2J b", text)
        self.assertNotIn("\x1b", text)


class ChainsFileTest(unittest.TestCase):
    def test_default_file(self):
        with open(app.DEFAULT_CHAINS_FILE, encoding="utf-8") as file:
            names = [name for name, _ in json.load(file, object_pairs_hook=list)]
        self.assertEqual(names, sorted(set(names)))
        chains = app.load_chains(app.DEFAULT_CHAINS_FILE)
        self.assertEqual(chains["cosmos"].proposal_url, "https://www.mintscan.io/cosmos/proposals/{id}")
        for chain in chains.values():
            with self.subTest(chain=chain.name):
                self.assertTrue(chain.rest.startswith("https://"))
                if chain.proposal_url is not None:
                    self.assertTrue(chain.proposal_url.startswith("https://"))
                    self.assertIn("{id}", chain.proposal_url)


class MainTest(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), FakeServer)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        FakeServer.routes = {}
        FakeServer.posts = []
        FakeServer.slack_status = 200
        FakeServer.telegram_status = 200
        patcher = mock.patch.object(app, "TELEGRAM_API", self.url)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_main(self, chains, *args, webhook=True):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "chains.json")
            with open(path, "w", encoding="utf-8") as file:
                json.dump({chain: f"{self.url}/{chain}" for chain in chains}, file)
            env = {
                "SLACK_WEBHOOK_URL": f"{self.url}/slack",
                "TELEGRAM_BOT_TOKEN": "123:secret",
                "TELEGRAM_CHAT_ID": "-100",
            } if webhook else {}
            self.out, self.err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), \
                    contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.err):
                return app.main(["--chains", path, *args])

    def test_sends_v1_and_v1beta1_proposals(self):
        FakeServer.routes = {
            "/new/cosmos/gov/v1/proposals": (200, {"proposals": [V1]}),
            "/old/cosmos/gov/v1beta1/proposals": (200, {"proposals": [V1BETA1]}),
        }
        self.assertEqual(self.run_main(["new", "old"], "--slack"), 0)
        self.assertEqual(len(FakeServer.posts), 1)
        text = FakeServer.posts[0][1]["text"]
        self.assertIn("*New* #7: Fund &lt;!channel&gt; &amp; co", text)
        self.assertIn("Voting ends: 2027-01-02 14:33 UTC", text)
        self.assertIn("https://www.mintscan.io/new/proposals/7", text)
        self.assertIn("*Old* #3: Old style", text)
        self.assertIn("https://www.mintscan.io/old/proposals/3", text)

    def test_broken_chains_do_not_block_the_others(self):
        FakeServer.routes = {
            "/html/cosmos/gov/v1/proposals": (200, "<html>"),
            "/down/cosmos/gov/v1/proposals": (500, "{}"),
            "/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]}),
        }
        self.assertEqual(self.run_main(["html", "down", "missing", "good"], "--slack"), 1)
        self.assertEqual(len(FakeServer.posts), 1)
        for chain in ("html", "down", "missing"):
            self.assertIn(f"proposals for {chain}:", self.err.getvalue())

    def test_chains_are_read_in_parallel(self):
        barrier = threading.Barrier(5, timeout=10)  # Only passes if all 5 are being read at once

        def fetch(endpoint):
            barrier.wait()
            return [{"id": endpoint}]

        chains = [app.Chain(name, name, None) for name in "edcba"]
        with mock.patch.object(app, "fetch_active_governance_proposals", fetch):
            active, errors = app.fetch_all(chains)
        self.assertEqual((active, errors), ([(chain, {"id": chain.name}) for chain in chains], {}))

    def test_proposals_are_sorted_by_deadline_across_chains(self):
        proposals = {
            "a": [{"id": "4", "voting_end_time": "2027-01-05T00:00:00Z"}, {"id": "5"}],
            "b": [{"id": "3", "voting_end_time": "2027-01-02T10:00:00.5Z"},
                  {"id": "1", "voting_end_time": "2026-12-31T23:00:00Z"}],
            "c": [{"id": "2", "voting_end_time": "2027-01-02T09:00:00Z"}],
        }
        with mock.patch.object(app, "fetch_active_governance_proposals", proposals.get):
            active, _ = app.fetch_all([app.Chain(name, name, None) for name in proposals])
        self.assertEqual([(chain.name, p["id"]) for chain, p in active],
                         [("b", "1"), ("c", "2"), ("b", "3"), ("a", "4"), ("a", "5")])

    def test_nothing_is_sent_without_proposals(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": []})}
        self.assertEqual(self.run_main(["good"], "--slack"), 0)
        self.assertEqual(FakeServer.posts, [])

    def test_slack_error(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]})}
        FakeServer.slack_status = 403
        self.assertEqual(self.run_main(["good"], "--slack"), 1)
        self.assertIn("403", self.err.getvalue())

    def test_prints_by_default(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]})}
        for webhook in (True, False):  # Setting the webhook is not enough to send to Slack
            with self.subTest(webhook=webhook):
                self.assertEqual(self.run_main(["good"], webhook=webhook), 0)
                self.assertIn("#7  Fund <!channel> & co", self.out.getvalue())
                self.assertEqual(FakeServer.posts, [])

    def test_notifications_need_their_settings(self):
        for option in ("--slack", "--telegram"):
            with self.subTest(option=option), self.assertRaises(SystemExit):
                self.run_main([], option, webhook=False)

    def test_telegram(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]})}
        self.assertEqual(self.run_main(["good"], "--telegram"), 0)
        [(path, body)] = FakeServer.posts
        self.assertEqual(path, "/bot123:secret/sendMessage")
        self.assertEqual((body["chat_id"], body["parse_mode"]), ("-100", "HTML"))
        self.assertIn('<a href="https://www.mintscan.io/good/proposals/7">Fund &lt;!channel&gt; &amp; co</a>',
                      body["text"])

    def test_one_failed_notification_does_not_block_the_other(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]})}
        FakeServer.slack_status = 500
        self.assertEqual(self.run_main(["good"], "--slack", "--telegram"), 1)
        self.assertEqual(len(FakeServer.posts), 2)
        self.assertIn("Sent the active proposals to Telegram", self.out.getvalue())

    def test_telegram_errors_do_not_leak_the_token(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]})}
        FakeServer.telegram_status = 401
        self.assertEqual(self.run_main(["good"], "--telegram"), 1)
        self.assertIn("401", self.err.getvalue())
        with mock.patch.object(app, "TELEGRAM_API", "http://127.0.0.1:1"):
            self.assertEqual(self.run_main(["good"], "--telegram"), 1)
        self.assertIn("ConnectionError", self.err.getvalue())
        self.assertNotIn("secret", self.err.getvalue() + self.out.getvalue())


if __name__ == "__main__":
    unittest.main()
