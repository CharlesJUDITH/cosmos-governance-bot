import unittest
from unittest import mock

try:
    from mcp import Client
except ImportError:
    raise unittest.SkipTest("requirements-mcp.txt is not installed")

import requests

from cosmos_governance import chains, mcp_server

CHAINS = {
    "good": chains.Chain("good", "https://good", "https://explorer/{id}"),
    "bad": chains.Chain("bad", "https://bad", None),
}
ACTIVE = {
    "id": "7",
    "title": "Fund it",
    "summary": "Long text",
    "status": "PROPOSAL_STATUS_VOTING_PERIOD",
    "final_tally_result": {"yes_count": "0"},
    "messages": [{"@type": "/cosmos.bank.v1beta1.MsgSend"}],
}
PASSED = {
    "id": "3",
    "status": "PROPOSAL_STATUS_PASSED",
    "final_tally_result": {"yes_count": "9"},
    "messages": [{"@type": "/legacy", "content": {"title": "Old", "description": "Old text"}}],
}


def fake_gov_get(endpoint, path, params=None):
    if endpoint == "https://bad":
        raise requests.ConnectionError("down")
    replies = {
        "proposals": {"proposals": [ACTIVE]},
        "proposals/7": {"proposal": ACTIVE},
        "proposals/7/tally": {"tally": {"yes_count": "5"}},
        "proposals/3": {"proposal": PASSED},
    }
    if path not in replies:
        response = requests.Response()
        response.status_code = 404
        raise requests.HTTPError("not found", response=response)
    return replies[path]


class McpServerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for name, fake in (("gov_get", fake_gov_get), ("load_chains", lambda _: CHAINS)):
            patcher = mock.patch.object(chains, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def call(self, tool, **arguments):
        async with Client(mcp_server.server) as client:
            return await client.call_tool(tool, arguments)

    async def test_tools_are_read_only(self):
        async with Client(mcp_server.server) as client:
            tools = (await client.list_tools()).tools
        self.assertEqual({t.name for t in tools}, {"list_chains", "list_active_proposals", "get_proposal"})
        self.assertTrue(all(t.annotations.read_only_hint for t in tools))

    async def test_list_active_proposals_reports_failed_chains(self):
        result = (await self.call("list_active_proposals")).structured_content
        self.assertEqual([p["title"] for p in result["proposals"]], ["Fund it"])
        self.assertEqual(result["proposals"][0]["url"], "https://explorer/7")
        self.assertEqual(list(result["errors"]), ["bad"])

    async def test_get_active_proposal_uses_live_tally(self):
        result = (await self.call("get_proposal", chain="good", proposal_id=7)).structured_content
        self.assertEqual(result["tally"], {"yes_count": "5"})
        self.assertEqual(result["summary"], "Long text")

    async def test_get_legacy_proposal_uses_final_tally(self):
        result = (await self.call("get_proposal", chain="good", proposal_id=3)).structured_content
        self.assertEqual((result["title"], result["summary"]), ("Old", "Old text"))
        self.assertEqual(result["tally"], {"yes_count": "9"})

    async def test_errors_are_explained(self):
        cases = [
            ({"chain": "nope", "proposal_id": 1}, "Available chains: good, bad"),
            ({"chain": "good", "proposal_id": 99}, "Proposal 99 not found on good"),
            ({"chain": "bad", "proposal_id": 1}, "Could not read bad"),
        ]
        for arguments, expected in cases:
            with self.subTest(arguments=arguments):
                result = await self.call("get_proposal", **arguments)
                self.assertTrue(result.is_error)
                self.assertIn(expected, result.content[0].text)


if __name__ == "__main__":
    unittest.main()
