"""Print the Cosmos governance proposals currently in voting period, or send them to Slack or Telegram."""
import argparse
import os
import sys

from .chains import DEFAULT_CHAINS_FILE, fetch_all, load_chains, select_chains
from .formatting import format_slack, format_telegram, format_terminal
from .notify import notify, post_to_slack, post_to_telegram


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chains", default=DEFAULT_CHAINS_FILE, help="path to the chains file")
    parser.add_argument("--only", metavar="NAMES", help="chains to read, separated by commas (default: all)")
    parser.add_argument("--slack", action="store_true", help="send to Slack instead of printing")
    parser.add_argument("--telegram", action="store_true", help="send to Telegram instead of printing")
    args = parser.parse_args(argv)

    webhook_url = os.environ.get("SLACK_WEBHOOK_URL")
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if args.slack and not webhook_url:
        parser.error("--slack needs the SLACK_WEBHOOK_URL environment variable")
    if args.telegram and not (token and chat_id):
        parser.error("--telegram needs the TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID environment variables")

    chains = load_chains(args.chains)
    if args.only is not None:
        try:
            chains = select_chains(chains, args.only)
        except ValueError as e:
            parser.error(f"--only: {e}")

    active, errors = fetch_all(chains.values())
    for chain, error in errors.items():
        print(f"Error fetching active proposals for {chain.name}: {error!r}", file=sys.stderr)
    ok = not errors

    if not active:
        print("No active proposals found.")  # Slack and Telegram reject empty messages
        return 0 if ok else 1
    if args.slack:
        ok = notify("Slack", post_to_slack, webhook_url, format_slack(active)) and ok
    if args.telegram:
        ok = notify("Telegram", post_to_telegram, token, chat_id, format_telegram(active)) and ok
    if not (args.slack or args.telegram):
        print(format_terminal(active))
    return 0 if ok else 1
