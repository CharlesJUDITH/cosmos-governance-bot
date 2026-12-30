"""Load the chains file, query the chains' governance API and parse the proposals."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple, Optional

import requests

TIMEOUT = 30  # seconds
MAX_WORKERS = 32  # Chains queried at the same time
DEFAULT_CHAINS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "chains.json")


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


def select_chains(chains, names):
    """Return the chains with the given comma-separated names, ignoring case."""
    by_name = {name.lower(): chain for name, chain in chains.items()}
    wanted = list(dict.fromkeys(name.strip().lower() for name in names.split(",") if name.strip()))
    if not wanted:
        raise ValueError("no chain given")
    unknown = [name for name in wanted if name not in by_name]
    if unknown:
        raise ValueError(f"not in the chains file: {', '.join(unknown)}")
    return {by_name[name].name: by_name[name] for name in wanted}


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

    Return a list of (chain, proposal) sorted by voting deadline, and the exceptions by chain. One
    broken chain does not prevent reading the others.
    """
    def fetch(chain):
        try:
            return fetch_active_governance_proposals(chain.rest), None
        except (requests.RequestException, ValueError, KeyError) as e:
            return [], e

    with ThreadPoolExecutor(MAX_WORKERS) as executor:
        results = dict(zip(chains, executor.map(fetch, chains)))
    active = [(chain, p) for chain, (proposals, _) in results.items() for p in proposals]
    active.sort(key=lambda item: item[1].get("voting_end_time") or "9999")  # Unknown deadlines last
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
