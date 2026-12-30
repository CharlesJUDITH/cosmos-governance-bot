"""Print the Cosmos governance proposals currently in voting period, or send them to Slack or Telegram."""
import argparse
import html
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple, Optional

import requests

TIMEOUT = 30  # seconds
MAX_WORKERS = 32  # Chains queried at the same time
TELEGRAM_API = "https://api.telegram.org"
TELEGRAM_MAX_LENGTH = 4096
MAX_TITLE_LENGTH = 300
DEFAULT_CHAINS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chains.json")


class Chain(NamedTuple):
    name: str
    rest: str  # REST (LCD) endpoint
    proposal_url: Optional[str]  # Explorer page of a proposal, with an {id} placeholder


def load_chains(filename):
    """Return the chains by name. A chain given as a plain endpoint uses Mintscan as its explorer."""
    with open(filename, "r", encoding="utf-8") as file:
        config = json.load(file)
    chains = {}
    for name, value in config.items():
        if isinstance(value, str):
            chains[name] = Chain(name, value, f"https://www.mintscan.io/{name}/proposals/{{id}}")
        else:
            chains[name] = Chain(name, value["rest"], value.get("proposal_url"))
    return chains


def gov_get(endpoint, path, params=None):
    """GET a path of the gov API as JSON, raising on any HTTP or JSON error."""
    base_url = f"{endpoint.rstrip('/')}/cosmos/gov"
    response = requests.get(f"{base_url}/v1/{path}", params=params, timeout=TIMEOUT)
    if response.status_code in (404, 501):  # Chain older than Cosmos SDK 0.46
        response = requests.get(f"{base_url}/v1beta1/{path}", params=params, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def fetch_active_governance_proposals(endpoint):
    """Return the proposals in voting period."""
    # 2 is PROPOSAL_STATUS_VOTING_PERIOD
    return gov_get(endpoint, "proposals", {"proposal_status": "2"})["proposals"]


def fetch_all(chains):
    """Fetch the active proposals of several chains in parallel.

    Return the proposals and the exceptions, both by chain and in the order of `chains`. One broken
    chain does not prevent reading the others.
    """
    def fetch(chain):
        try:
            return fetch_active_governance_proposals(chain.rest), None
        except (requests.RequestException, ValueError, KeyError) as e:
            return [], e

    with ThreadPoolExecutor(MAX_WORKERS) as executor:
        results = dict(zip(chains, executor.map(fetch, chains)))
    active = {chain: proposals for chain, (proposals, _) in results.items() if proposals}
    errors = {chain: error for chain, (_, error) in results.items() if error}
    return active, errors


def proposal_id(proposal):
    return proposal.get("id") or proposal["proposal_id"]  # v1 or v1beta1


def proposal_title(proposal):
    """Find the title, which moved around between Cosmos SDK versions."""
    if proposal.get("title"):  # v1, SDK 0.47+
        return proposal["title"]
    # Legacy content: wrapped in a message in v1, at the top level in v1beta1
    for item in [proposal, *(proposal.get("messages") or [])]:
        content = item.get("content")
        if isinstance(content, dict) and content.get("title"):
            return content["title"]
    try:  # v1, SDK 0.46: the title is only in the metadata, when it is inline JSON
        metadata = json.loads(proposal.get("metadata") or "")
    except ValueError:
        metadata = None
    if isinstance(metadata, dict) and metadata.get("title"):
        return str(metadata["title"])
    return "No title available"


def proposal_link(chain, proposal):
    """Return the explorer page of a proposal, or None if the chain has no known explorer."""
    if not chain.proposal_url:
        return None
    return chain.proposal_url.replace("{id}", str(proposal_id(proposal)))


def proposal_details(chain, proposal):
    """Return the ID, title, voting end and link (or None) to show for a proposal."""
    pid = proposal_id(proposal)
    # Titles are written by anyone: drop line breaks and terminal control characters
    title = "".join(c if c.isprintable() else " " for c in proposal_title(proposal)).strip()
    if len(title) > MAX_TITLE_LENGTH:
        title = title[:MAX_TITLE_LENGTH] + "..."
    voting_end = (proposal.get("voting_end_time") or "")[:16].replace("T", " ")
    return pid, title, f"{voting_end} UTC" if voting_end else "unknown", proposal_link(chain, proposal)


def format_terminal(active):
    lines = []
    for chain, proposals in active.items():
        header = f"{chain.name.title()} - {len(proposals)} active proposal{'s' if len(proposals) > 1 else ''}"
        lines += [header, "=" * len(header), ""]
        for proposal in proposals:
            pid, title, voting_end, link = proposal_details(chain, proposal)
            lines += [f"  #{pid}  {title}", f"  Voting ends: {voting_end}"]
            lines += [f"  {link}", ""] if link else [""]
    return "\n".join(lines)


def format_slack(active):
    lines = []
    for chain, proposals in active.items():
        lines.append(f"*Active Governance Proposals for {chain.name.title()}:*")
        for proposal in proposals:
            pid, title, voting_end, link = proposal_details(chain, proposal)
            # Escaping prevents a title from injecting links or mentions
            title = html.escape(title, quote=False)
            lines += [f"Proposal ID: {pid}", f"Title: {title}", f"Voting ends: {voting_end}"]
            lines += [f"Details: {link}", ""] if link else [""]
    return "\n".join(lines)


def format_telegram(active):
    """Return a list of HTML messages, split between proposals to fit Telegram's length limit."""
    messages = []
    for chain, proposals in active.items():
        header = f"<b>Active Governance Proposals for {html.escape(chain.name.title())}</b>\n\n"
        for proposal in proposals:
            pid, title, voting_end, link = proposal_details(chain, proposal)
            title = html.escape(title)
            if link:
                title = f'<a href="{html.escape(link)}">{title}</a>'
            block = f"{header}#{pid} {title}\nVoting ends: {voting_end}\n\n"
            header = ""
            # Telegram counts UTF-16 code units
            if messages and len((messages[-1] + block).encode("utf-16-le")) // 2 <= TELEGRAM_MAX_LENGTH:
                messages[-1] += block
            else:
                messages.append(block)
    return messages


def post_to_slack(webhook_url, message):
    response = requests.post(webhook_url, json={"text": message}, timeout=TIMEOUT)
    if response.status_code != 200:
        raise RuntimeError(f"error {response.status_code}: {response.text}")


def post_to_telegram(token, chat_id, messages):
    for message in messages:
        response = requests.post(f"{TELEGRAM_API}/bot{token}/sendMessage", timeout=TIMEOUT, json={
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        })
        if response.status_code != 200:
            raise RuntimeError(f"error {response.status_code}: {response.text}")


def notify(name, post, *args):
    """Send with a post_to_* function and return whether it worked."""
    try:
        post(*args)
    except requests.RequestException as e:
        # The exception text contains the URL, which includes the webhook or token secret
        print(f"Error posting to {name}: {type(e).__name__}", file=sys.stderr)
        return False
    except RuntimeError as e:
        print(f"Error posting to {name}: {e}", file=sys.stderr)
        return False
    print(f"Sent the active proposals to {name}.")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chains", default=DEFAULT_CHAINS_FILE, help="path to the chains file")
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

    active, errors = fetch_all(load_chains(args.chains).values())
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


if __name__ == "__main__":
    sys.exit(main())
