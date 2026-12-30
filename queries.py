"""Read-only governance queries shared by the MCP server and the HTTP API."""
from concurrent.futures import ThreadPoolExecutor

import requests

import app

FETCH_ERRORS = (requests.RequestException, ValueError, KeyError)


class NotFoundError(Exception):
    """The chain or the proposal does not exist."""


class UpstreamError(Exception):
    """The chain's endpoint could not be read."""


def load_chains():
    return app.load_chain_endpoints(app.DEFAULT_CHAINS_FILE)


def get_endpoint(chains, chain):
    if chain not in chains:
        raise NotFoundError(f"Unknown chain {chain!r}. Available chains: {', '.join(chains)}")
    return chains[chain]


def http_status(error):
    response = getattr(error, "response", None)
    return None if response is None else response.status_code


def describe(error):
    """Describe a fetch error without its URL, which may contain a private endpoint's API key."""
    status = http_status(error)
    return f"HTTP {status}" if status else type(error).__name__


def summarize(chain, proposal):
    pid = app.proposal_id(proposal)
    return {
        "chain": chain,
        "id": pid,
        "title": app.proposal_title(proposal),
        "status": proposal.get("status"),
        "voting_end_time": proposal.get("voting_end_time"),
        "url": app.generate_mintscan_link(chain, pid),
    }


def proposal_summary(proposal):
    """Find the description: like the title, it depends on the Cosmos SDK version."""
    if proposal.get("summary"):
        return proposal["summary"]
    for item in [proposal, *(proposal.get("messages") or [])]:
        content = item.get("content")
        if isinstance(content, dict) and content.get("description"):
            return content["description"]
    return None


def list_active_proposals(chain=None):
    """Return the proposals in voting period, and the errors of the chains that failed."""
    chains = load_chains()
    if chain is not None:
        chains = {chain: get_endpoint(chains, chain)}

    def fetch(item):
        name, endpoint = item
        try:
            return [summarize(name, p) for p in app.fetch_active_governance_proposals(endpoint)], None
        except FETCH_ERRORS as e:
            return [], describe(e)

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = dict(zip(chains, executor.map(fetch, chains.items())))
    return {
        "proposals": [p for proposals, _ in results.values() for p in proposals],
        "errors": {name: error for name, (_, error) in results.items() if error},
    }


def get_proposal(chain, proposal_id):
    """Return one proposal with its full text and its tally: live while voting, final afterwards."""
    endpoint = get_endpoint(load_chains(), chain)
    try:
        proposal = app.gov_get(endpoint, f"proposals/{proposal_id}")["proposal"]
        if proposal.get("status") == "PROPOSAL_STATUS_VOTING_PERIOD":
            tally = app.gov_get(endpoint, f"proposals/{proposal_id}/tally")["tally"]
        else:
            tally = proposal.get("final_tally_result")
    except FETCH_ERRORS as e:
        if http_status(e) == 404:
            raise NotFoundError(f"Proposal {proposal_id} not found on {chain}") from e
        raise UpstreamError(f"Could not read {chain}: {describe(e)}") from e
    return {
        **summarize(chain, proposal),
        "summary": proposal_summary(proposal),
        "proposer": proposal.get("proposer"),
        "submit_time": proposal.get("submit_time"),
        "voting_start_time": proposal.get("voting_start_time"),
        "message_types": [m.get("@type") for m in proposal.get("messages") or []],
        "tally": tally,
    }
