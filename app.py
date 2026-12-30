"""Print the Cosmos governance proposals currently in voting period, or send them to Slack."""
import argparse
import json
import os
import sys

import requests

TIMEOUT = 30  # seconds
DEFAULT_CHAINS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chains.json")


def load_chain_endpoints(filename):
    with open(filename, "r", encoding="utf-8") as file:
        return json.load(file)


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


def escape_slack(text):
    """Escape Slack control characters, so a title cannot inject links or mentions."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def generate_mintscan_link(chain, proposal_id):
    return f"https://www.mintscan.io/{chain}/proposals/{proposal_id}"


def format_message(chain, proposals):
    lines = [f"*Active Governance Proposals for {chain.title()}:*"]
    for proposal in proposals:
        pid = proposal_id(proposal)
        lines.append(f"Proposal ID: {pid}")
        lines.append(f"Title: {escape_slack(proposal_title(proposal))}")
        voting_end = proposal.get("voting_end_time")
        if voting_end:
            lines.append(f"Voting ends: {voting_end[:16].replace('T', ' ')} UTC")
        lines.append(f"Details: {generate_mintscan_link(chain, pid)}")
        lines.append("")
    return "\n".join(lines)


def post_to_slack(webhook_url, message):
    response = requests.post(webhook_url, json={"text": message}, timeout=TIMEOUT)
    if response.status_code != 200:
        raise RuntimeError(f"Slack returned an error {response.status_code}: {response.text}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chains", default=DEFAULT_CHAINS_FILE, help="path to the chains file")
    parser.add_argument("--slack", action="store_true", help="send the message to Slack instead of printing it")
    args = parser.parse_args(argv)

    webhook_url = os.environ.get("SLACK_WEBHOOK_URL")
    if args.slack and not webhook_url:
        parser.error("--slack needs the SLACK_WEBHOOK_URL environment variable")

    messages = []
    failed = False
    for chain, endpoint in load_chain_endpoints(args.chains).items():
        try:
            proposals = fetch_active_governance_proposals(endpoint)
            if proposals:
                messages.append(format_message(chain, proposals))
        except (requests.RequestException, ValueError, KeyError) as e:
            # One broken chain must not prevent reporting the others
            print(f"Error fetching active proposals for {chain}: {e!r}", file=sys.stderr)
            failed = True

    if not messages:
        print("No active proposals found.")  # Slack rejects empty messages
    elif not args.slack:
        print("\n".join(messages))
    else:
        try:
            post_to_slack(webhook_url, "\n".join(messages))
        except requests.RequestException as e:
            # The exception text contains the webhook URL, which is a secret
            print(f"Error posting to Slack: {type(e).__name__}", file=sys.stderr)
            return 1
        except RuntimeError as e:
            print(f"Error posting to Slack: {e}", file=sys.stderr)
            return 1
        print(f"Sent active proposals for {len(messages)} chain(s) to Slack.")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
