"""Remember what was sent, so that each proposal is sent once, then once more shortly before its deadline.

The state is {channel: {"<chain>/<proposal ID>": {"deadline": str, "reminded": bool}}}.
"""
import json
import os
from datetime import datetime, timedelta, timezone

from .chains import proposal_id

DEFAULT_STATE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sent.json")
REMINDER = timedelta(hours=24)


def load_state(filename):
    try:
        with open(filename, "r", encoding="utf-8") as file:
            state = json.load(file)
    except FileNotFoundError:
        return {}
    if not isinstance(state, dict):
        raise ValueError("not a JSON object")
    return state


def save_state(filename, state):
    temporary = f"{filename}.tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(state, file, indent=4)
    os.replace(temporary, filename)  # Never leaves a half-written file


def timestamp(time):
    """Format like the chains do, without the fraction, so that timestamps compare as strings."""
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def key(chain, proposal):
    return f"{chain.name}/{proposal_id(proposal)}"


def deadline(proposal):
    return (proposal.get("voting_end_time") or "9999")[:19]


def forget_closed(sent, now=None):
    """Return what was sent without the proposals whose voting ended."""
    now = now or datetime.now(timezone.utc)
    return {k: entry for k, entry in sent.items() if entry["deadline"] > timestamp(now)}


def select_due(active, sent, now=None):
    """Return the proposals that were never sent, and those to send again as their deadline is close."""
    now = now or datetime.now(timezone.utc)
    # A chain can still list a proposal for a moment after its deadline
    still_open = [(chain, p) for chain, p in active if deadline(p) > timestamp(now)]
    new = [(chain, p) for chain, p in still_open if key(chain, p) not in sent]
    closing = [(chain, p) for chain, p in still_open
               if key(chain, p) in sent and not sent[key(chain, p)]["reminded"]
               and deadline(p) <= timestamp(now + REMINDER)]
    return new, closing


def mark_sent(sent, proposals, now=None):
    """Record sent proposals. One that is already close to its deadline needs no reminder."""
    now = now or datetime.now(timezone.utc)
    for chain, p in proposals:
        sent[key(chain, p)] = {"deadline": deadline(p), "reminded": deadline(p) <= timestamp(now + REMINDER)}
