# cosmos governance bot

Cosmos governance bot that prints the proposals currently in voting period, or sends them to Slack or
Telegram.

## Installation

Python 3.11+ is required, and the latest version is recommended.

```
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

## Configuration

### Slack (optional)

Only needed to send the proposals to Slack. Create an [incoming webhook](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/)
and export its URL. It is a secret: do not commit it.

```
export SLACK_WEBHOOK_URL='https://hooks.slack.com/services/...'
```

### Telegram (optional)

1. Send `/newbot` to [@BotFather](https://t.me/BotFather) and copy the token it gives you. It is a
   secret: do not commit it.
2. Send any message to your new bot, or add it to a group and send `/start` there.
3. Open `https://api.telegram.org/bot<token>/getUpdates` and copy the `id` found under `chat`. Group
   IDs are negative.

```
export TELEGRAM_BOT_TOKEN='123456:ABC...'
export TELEGRAM_CHAT_ID='123456789'
```

To post in a channel, add the bot as an administrator and use `@channelname` as the chat ID.

### Chains

`chains.json` lists the chains and their REST (LCD) endpoints. It covers the live chains of the
[chain registry](https://github.com/cosmos/chain-registry) that have a reliable public endpoint. Add
or remove chains as you like:

```
{
    "cosmos": "https://cosmos-api.polkachu.com",
    "juno": {
        "rest": "https://juno-rest.publicnode.com",
        "proposal_url": "https://ezstaking.app/juno/proposals/{id}"
    }
}
```

- With only an endpoint, the bot links to Mintscan. The key must then be the name Mintscan uses in
  its URLs (`https://www.mintscan.io/<name>`).
- For any other explorer, set `proposal_url`, where `{id}` is replaced by the proposal ID. Without
  it, or with `null`, proposals are shown without a link.
- The default endpoints are public ones. You can use your own node, or another one from the chain
  registry.

## Run

Print the active proposals, soonest voting deadline first:

`python app.py`

Only read the chains you care about, using their names in `chains.json`:

`python app.py --only cosmos,osmosis,injective`

Send the proposals to Slack, Telegram, or both, instead of printing them:

```
python app.py --slack
python app.py --telegram
python app.py --slack --telegram
python app.py --only cosmos,osmosis --telegram
```

Nothing is sent without these options, even if the environment variables are set.

Each proposal is sent once, when it enters voting, then once more as a reminder when its voting closes
within 24 hours. The bot remembers what it sent in `sent.json`; use `--state` or the `STATE_FILE`
environment variable to store it elsewhere. Add `--all` to send all the active proposals anyway.

Run it regularly, for example every hour with cron:

```
0 * * * * SLACK_WEBHOOK_URL='https://hooks.slack.com/services/...' /path/to/.venv/bin/python /path/to/app.py --slack
```

The exit code is 1 if a chain could not be read or if a message could not be sent. The other chains
are still reported when one fails.

## HTTP API

`python api.py` serves the proposals as JSON on http://127.0.0.1:8000. Use `--host` and `--port` to
change the address. It needs no Slack webhook.

| Path | Description |
| --- | --- |
| `/proposals` | Proposals in voting period on all chains, soonest deadline first. Chains that failed are listed in `errors` |
| `/proposals?chain=cosmos` | The same, on one chain |
| `/proposals/cosmos/50` | Full text, status and vote tally of one proposal |
| `/chains` | The chains in `chains.json` |
| `/health` | Health check |

Errors are returned as `{"error": "..."}` with status 404 (unknown chain or proposal) or 502 (the
chain could not be read). Results are cached for one minute. The API has no authentication or
HTTPS: put it behind a reverse proxy to expose it on the internet.

## Docker

The same image runs the bot, the API and the MCP server:

```
docker build -t cosmos-governance-bot .

# Bot, once
docker run --rm cosmos-governance-bot

# Bot, with notifications. The volume remembers what was sent
docker run --rm -v cosmos-governance:/data -e SLACK_WEBHOOK_URL cosmos-governance-bot app.py --slack
docker run --rm -v cosmos-governance:/data -e TELEGRAM_BOT_TOKEN -e TELEGRAM_CHAT_ID cosmos-governance-bot app.py --telegram

# HTTP API, on http://localhost:8000
docker run --rm -p 127.0.0.1:8000:8000 cosmos-governance-bot api.py --host 0.0.0.0

# MCP server, as the command of an MCP client
docker run --rm -i cosmos-governance-bot mcp_server.py
```

To use your own chains, add `-v "$PWD/chains.json:/app/chains.json:ro"`.

## MCP server

`mcp_server.py` lets AI agents query the same chains. It is read-only: it cannot vote or post to
Slack, and needs no secrets.

| Tool | Description |
| --- | --- |
| `list_chains` | The chains in `chains.json` |
| `list_active_proposals` | Proposals in voting period, on one chain or all of them |
| `get_proposal` | Full text, status and vote tally of one proposal |

With [uv](https://docs.astral.sh/uv/) installed, Claude Code picks it up from
`.mcp.json` when started in this directory. For any other MCP client, use this configuration:

```
{
    "mcpServers": {
        "cosmos-governance": {
            "command": "uv",
            "args": [
                "run", "--no-project", "--python", ">=3.11",
                "--with-requirements", "/path/to/requirements-mcp.txt",
                "/path/to/mcp_server.py"
            ]
        }
    }
}
```

## Tests

To run all the tests, including the MCP ones:

```
pip install -r requirements-mcp.txt
python -m unittest
```

With only `requirements.txt`, the MCP tests are skipped. GitHub Actions runs everything on each pull
request, and checks the Docker image.
