"""Print the Cosmos governance proposals currently in voting period, or send them to Slack or Telegram."""
import argparse
import os
import sys

from .chains import DEFAULT_CHAINS_FILE, fetch_all, load_chains, select_chains
from .formatting import format_slack, format_telegram, format_terminal
from .notify import notify, post_to_slack, post_to_telegram
from .state import DEFAULT_STATE_FILE, forget_closed, load_state, mark_sent, save_state, select_due


def send(name, active, sent, send_all, save, format_active, post, *args):
    """Send the proposals that are due to a channel, record them in sent, and return whether it worked."""
    if send_all:
        groups = [("Active governance proposals", active)]
    else:
        new, closing = select_due(active, sent)
        groups = [("Voting closes within 24 hours", closing), ("New governance proposals", new)]
    ok = True
    for heading, proposals in groups:
        if not proposals:
            continue
        if notify(name, post, *args, format_active(proposals, heading)):
            mark_sent(sent, proposals)
            save()
            print(f"Sent to {name}: {heading} ({len(proposals)})")
        else:
            ok = False
    if not any(proposals for _, proposals in groups):
        print(f"Nothing new to send to {name}.")
    return ok


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chains", default=DEFAULT_CHAINS_FILE, help="path to the chains file")
    parser.add_argument("--only", metavar="NAMES", help="chains to read, separated by commas (default: all)")
    parser.add_argument("--slack", action="store_true", help="send to Slack instead of printing")
    parser.add_argument("--telegram", action="store_true", help="send to Telegram instead of printing")
    parser.add_argument("--all", action="store_true", help="send all the active proposals, even if already sent")
    parser.add_argument("--state", default=os.environ.get("STATE_FILE") or DEFAULT_STATE_FILE,
                        help="path to the file that remembers what was sent")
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
    if not (args.slack or args.telegram):
        print(format_terminal(active))
        return 0 if ok else 1

    try:
        state = {name: forget_closed(sent) for name, sent in load_state(args.state).items()}
        save_state(args.state, state)  # Before sending: if it fails, every run would repeat the messages
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"Nothing sent, cannot use the state file {args.state}: {e!r}", file=sys.stderr)
        return 1

    def save():
        save_state(args.state, state)

    if args.slack:
        ok = send("Slack", active, state.setdefault("slack", {}), args.all, save,
                  format_slack, post_to_slack, webhook_url) and ok
    if args.telegram:
        ok = send("Telegram", active, state.setdefault("telegram", {}), args.all, save,
                  format_telegram, post_to_telegram, token, chat_id) and ok
    return 0 if ok else 1
