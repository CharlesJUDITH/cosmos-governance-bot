"""Format the active proposals for the terminal, Slack and Telegram."""
import html

from .chains import proposal_id, proposal_link, proposal_title

TELEGRAM_MAX_LENGTH = 4096
MAX_TITLE_LENGTH = 300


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
    header = f"{len(active)} active proposal{'s' if len(active) > 1 else ''}, by voting deadline"
    lines = [header, "=" * len(header), ""]
    for chain, proposal in active:
        pid, title, voting_end, link = proposal_details(chain, proposal)
        lines += [f"  {chain.name.title()} #{pid}  {title}", f"  Voting ends: {voting_end}"]
        lines += [f"  {link}", ""] if link else [""]
    return "\n".join(lines)


def format_slack(active):
    lines = ["*Active Governance Proposals, by voting deadline:*", ""]
    for chain, proposal in active:
        pid, title, voting_end, link = proposal_details(chain, proposal)
        # Escaping prevents a title from injecting links or mentions
        title = html.escape(title, quote=False)
        lines += [f"*{chain.name.title()}* #{pid}: {title}", f"Voting ends: {voting_end}"]
        lines += [f"Details: {link}", ""] if link else [""]
    return "\n".join(lines)


def format_telegram(active):
    """Return a list of HTML messages, split between proposals to fit Telegram's length limit."""
    messages = ["<b>Active Governance Proposals, by voting deadline</b>\n\n"]
    for chain, proposal in active:
        pid, title, voting_end, link = proposal_details(chain, proposal)
        title = html.escape(title)
        if link:
            title = f'<a href="{html.escape(link)}">{title}</a>'
        block = f"<b>{html.escape(chain.name.title())}</b> #{pid} {title}\nVoting ends: {voting_end}\n\n"
        # Telegram counts UTF-16 code units
        if len((messages[-1] + block).encode("utf-16-le")) // 2 <= TELEGRAM_MAX_LENGTH:
            messages[-1] += block
        else:
            messages.append(block)
    return messages
