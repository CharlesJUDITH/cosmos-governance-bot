"""Read-only governance queries shared by the MCP server and the HTTP API."""
import requests

from . import chains

FETCH_ERRORS = (requests.RequestException, ValueError, KeyError)


class NotFoundError(Exception):
    """The chain or the proposal does not exist."""


class UpstreamError(Exception):
    """The chain's endpoint could not be read."""


def load_chains():
    return chains.load_chains(chains.DEFAULT_CHAINS_FILE)


def get_chain(available, name):
    if name not in available:
        raise NotFoundError(f"Unknown chain {name!r}. Available chains: {', '.join(available)}")
    return available[name]


def http_status(error):
    response = getattr(error, "response", None)
    return None if response is None else response.status_code


def describe(error):
    """Describe a fetch error without its URL, which may contain a private endpoint's API key."""
    status = http_status(error)
    return f"HTTP {status}" if status else type(error).__name__


def summarize(chain, proposal):
    return {
        "chain": chain.name,
        "id": chains.proposal_id(proposal),
        "title": chains.proposal_title(proposal),
        "status": proposal.get("status"),
        "voting_end_time": proposal.get("voting_end_time"),
        "url": chains.proposal_link(chain, proposal),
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


def list_active_proposals(name=None):
    """Return the proposals in voting period by deadline, and the errors of the chains that failed."""
    available = load_chains()
    selected = available.values() if name is None else [get_chain(available, name)]
    active, errors = chains.fetch_all(selected)
    return {
        "proposals": [summarize(chain, proposal) for chain, proposal in active],
        "errors": {chain.name: describe(error) for chain, error in errors.items()},
    }


def get_proposal(name, proposal_id):
    """Return one proposal with its full text and its tally: live while voting, final afterwards."""
    chain = get_chain(load_chains(), name)
    try:
        proposal = chains.gov_get(chain.rest, f"proposals/{proposal_id}")["proposal"]
        if proposal.get("status") == "PROPOSAL_STATUS_VOTING_PERIOD":
            tally = chains.gov_get(chain.rest, f"proposals/{proposal_id}/tally")["tally"]
        else:
            tally = proposal.get("final_tally_result")
    except FETCH_ERRORS as e:
        if http_status(e) == 404:
            raise NotFoundError(f"Proposal {proposal_id} not found on {name}") from e
        raise UpstreamError(f"Could not read {name}: {describe(e)}") from e
    return {
        **summarize(chain, proposal),
        "summary": proposal_summary(proposal),
        "proposer": proposal.get("proposer"),
        "submit_time": proposal.get("submit_time"),
        "voting_start_time": proposal.get("voting_start_time"),
        "message_types": [m.get("@type") for m in proposal.get("messages") or []],
        "tally": tally,
    }
