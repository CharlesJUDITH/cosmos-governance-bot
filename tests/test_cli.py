import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from cosmos_governance import cli, notify, state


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


V1 = {"id": "7", "title": "Fund <!channel> & co", "voting_end_time": "2999-01-02T14:33:54.8Z"}
V1BETA1 = {"proposal_id": "3", "content": {"title": "Old style"}}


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
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = os.path.join(directory.name, "sent.json")
        patcher = mock.patch.object(notify, "TELEGRAM_API", self.url)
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
                return cli.main(["--chains", path, "--state", self.state, *args])

    def test_sends_v1_and_v1beta1_proposals(self):
        FakeServer.routes = {
            "/new/cosmos/gov/v1/proposals": (200, {"proposals": [V1]}),
            "/old/cosmos/gov/v1beta1/proposals": (200, {"proposals": [V1BETA1]}),
        }
        self.assertEqual(self.run_main(["new", "old"], "--slack"), 0)
        self.assertEqual(len(FakeServer.posts), 1)
        text = FakeServer.posts[0][1]["text"]
        self.assertIn("*New* #7: Fund &lt;!channel&gt; &amp; co", text)
        self.assertIn("Voting ends: 2999-01-02 14:33 UTC", text)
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

    def test_only_reads_the_selected_chains(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]})}
        self.assertEqual(self.run_main(["good", "down"], "--only", "Good"), 0)  # "down" would fail
        self.assertIn("Good #7", self.out.getvalue())
        with self.assertRaises(SystemExit):
            self.run_main(["good"], "--only", "good,typo", "--slack")
        self.assertIn("typo", self.err.getvalue())
        self.assertEqual(FakeServer.posts, [])

    def run_and_get_texts(self, *args, status=0):
        FakeServer.posts.clear()
        self.assertEqual(self.run_main(["good"], *args), status, self.err.getvalue())
        return [body["text"] for _, body in FakeServer.posts]

    def test_proposals_are_sent_once_then_before_their_deadline(self):
        def closing_in(hours):
            return state.timestamp(datetime.now(timezone.utc) + timedelta(hours=hours)) + ".5Z"

        proposals = [{"id": "1", "title": "First", "voting_end_time": closing_in(48)}]
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": proposals})}
        [text] = self.run_and_get_texts("--slack")
        self.assertIn("New governance proposals", text)
        self.assertEqual(self.run_and_get_texts("--slack"), [])
        self.assertIn("Nothing new to send to Slack", self.out.getvalue())
        self.assertEqual(len(self.run_and_get_texts("--slack", "--telegram")), 1)  # New on Telegram only

        proposals.append({"id": "2", "title": "Second", "voting_end_time": closing_in(5)})
        [text] = self.run_and_get_texts("--slack")
        self.assertIn("Second", text)
        self.assertNotIn("First", text)

        proposals[0]["voting_end_time"] = closing_in(23)
        [text] = self.run_and_get_texts("--slack")
        self.assertIn("Voting closes within 24 hours", text)
        self.assertIn("First", text)
        self.assertNotIn("Second", text)  # It was already close to its deadline when sent
        self.assertEqual(self.run_and_get_texts("--slack"), [])
        [text] = self.run_and_get_texts("--slack", "--all")
        self.assertIn("First", text)
        self.assertIn("Second", text)

        proposals[0]["voting_end_time"] = closing_in(-1)  # Closed, but still listed by the chain
        self.assertEqual(self.run_and_get_texts("--slack"), [])

    def test_failed_messages_are_sent_again(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]})}
        FakeServer.slack_status = 500
        self.run_and_get_texts("--slack", status=1)
        FakeServer.slack_status = 200
        self.assertEqual(len(self.run_and_get_texts("--slack")), 1)

    def test_nothing_is_sent_without_a_usable_state_file(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]})}
        for content in ("{", "[]", '{"slack": {"good/7": {}}}'):
            with self.subTest(content=content):
                with open(self.state, "w", encoding="utf-8") as file:
                    file.write(content)
                self.assertEqual(self.run_and_get_texts("--slack", status=1), [])
                self.assertIn("cannot use the state file", self.err.getvalue())
        self.state = os.path.join(self.state, "missing", "sent.json")
        self.assertEqual(self.run_and_get_texts("--slack", status=1), [])

    def test_printing_ignores_the_state(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]})}
        for _ in range(2):
            self.run_and_get_texts()
            self.assertIn("#7", self.out.getvalue())
        self.assertFalse(os.path.exists(self.state))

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
        self.assertIn("Sent to Telegram", self.out.getvalue())

    def test_telegram_errors_do_not_leak_the_token(self):
        FakeServer.routes = {"/good/cosmos/gov/v1/proposals": (200, {"proposals": [V1]})}
        FakeServer.telegram_status = 401
        self.assertEqual(self.run_main(["good"], "--telegram"), 1)
        self.assertIn("401", self.err.getvalue())
        with mock.patch.object(notify, "TELEGRAM_API", "http://127.0.0.1:1"):
            self.assertEqual(self.run_main(["good"], "--telegram"), 1)
        self.assertIn("ConnectionError", self.err.getvalue())
        self.assertNotIn("secret", self.err.getvalue() + self.out.getvalue())


if __name__ == "__main__":
    unittest.main()
