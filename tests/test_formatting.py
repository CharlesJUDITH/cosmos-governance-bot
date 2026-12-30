import unittest
from functools import partial

from cosmos_governance import formatting
from cosmos_governance.chains import Chain

CHAIN = Chain("one", "https://rest", "https://explorer/gov/{id}")
PROPOSAL = {"id": "7", "title": "Fund it", "voting_end_time": "2027-01-02T14:33:54.8Z"}


class FormatTest(unittest.TestCase):
    def test_links_are_optional(self):
        for name, format_active in (
            ("terminal", formatting.format_terminal),
            ("slack", partial(formatting.format_slack, heading="New")),
            ("telegram", partial(formatting.format_telegram, heading="New")),
        ):
            with self.subTest(format=name):
                self.assertIn("https://explorer/gov/7", str(format_active([(CHAIN, PROPOSAL)])))
                without = str(format_active([(CHAIN._replace(proposal_url=None), PROPOSAL)]))
                self.assertIn("Fund", without)
                self.assertNotIn("http", without)
                self.assertNotIn("None", without)

    def test_telegram_messages_fit_the_limit(self):
        proposals = [{"id": str(i), "title": "\U0001f680&" * 500} for i in range(30)]
        messages = formatting.format_telegram([(CHAIN, proposal) for proposal in proposals * 2], "New")
        self.assertGreater(len(messages), 1)
        for message in messages:
            self.assertLessEqual(len(message.encode("utf-16-le")) // 2, 4096)
            self.assertEqual(message.count("<a "), message.count("</a>"))
        self.assertEqual("".join(messages).count("<a "), 60)

    def test_titles_cannot_control_the_terminal(self):
        text = formatting.format_terminal([(CHAIN, {"id": "1", "title": "a\x1b[2J\nb"})])
        self.assertIn("#1  a [2J b", text)
        self.assertNotIn("\x1b", text)


if __name__ == "__main__":
    unittest.main()
