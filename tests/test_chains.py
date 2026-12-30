import json
import threading
import unittest
from unittest import mock

from cosmos_governance import chains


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
                self.assertEqual(chains.proposal_title(proposal), expected)


class ChainsFileTest(unittest.TestCase):
    def test_default_file(self):
        with open(chains.DEFAULT_CHAINS_FILE, encoding="utf-8") as file:
            names = [name for name, _ in json.load(file, object_pairs_hook=list)]
        self.assertEqual(names, sorted(set(names)))
        loaded = chains.load_chains(chains.DEFAULT_CHAINS_FILE)
        self.assertEqual(loaded["cosmos"].proposal_url, "https://www.mintscan.io/cosmos/proposals/{id}")
        for chain in loaded.values():
            with self.subTest(chain=chain.name):
                self.assertTrue(chain.rest.startswith("https://"))
                if chain.proposal_url is not None:
                    self.assertTrue(chain.proposal_url.startswith("https://"))
                    self.assertIn("{id}", chain.proposal_url)


class SelectChainsTest(unittest.TestCase):
    CHAINS = {name: chains.Chain(name, name, None) for name in ("cosmos", "Osmosis", "regen")}

    def test_selection(self):
        for names in ("osmosis,cosmos", " Osmosis , COSMOS,,cosmos"):
            with self.subTest(names=names):
                self.assertEqual(list(chains.select_chains(self.CHAINS, names)), ["Osmosis", "cosmos"])

    def test_mistakes_are_reported(self):
        for names, expected in (("cosmos,nope,typo", "nope, typo"), ("", "no chain"), (" , ", "no chain")):
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, expected):
                chains.select_chains(self.CHAINS, names)


class FetchAllTest(unittest.TestCase):
    def test_chains_are_read_in_parallel(self):
        barrier = threading.Barrier(5, timeout=10)  # Only passes if all 5 are being read at once

        def fetch(endpoint):
            barrier.wait()
            return [{"id": endpoint}]

        selected = [chains.Chain(name, name, None) for name in "edcba"]
        with mock.patch.object(chains, "fetch_active_governance_proposals", fetch):
            active, errors = chains.fetch_all(selected)
        self.assertEqual((active, errors), ([(chain, {"id": chain.name}) for chain in selected], {}))

    def test_proposals_are_sorted_by_deadline_across_chains(self):
        proposals = {
            "a": [{"id": "4", "voting_end_time": "2027-01-05T00:00:00Z"}, {"id": "5"}],
            "b": [{"id": "3", "voting_end_time": "2027-01-02T10:00:00.5Z"},
                  {"id": "1", "voting_end_time": "2026-12-31T23:00:00Z"}],
            "c": [{"id": "2", "voting_end_time": "2027-01-02T09:00:00Z"}],
        }
        with mock.patch.object(chains, "fetch_active_governance_proposals", proposals.get):
            active, _ = chains.fetch_all([chains.Chain(name, name, None) for name in proposals])
        self.assertEqual([(chain.name, p["id"]) for chain, p in active],
                         [("b", "1"), ("c", "2"), ("b", "3"), ("a", "4"), ("a", "5")])


if __name__ == "__main__":
    unittest.main()
