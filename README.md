# cosmos governance bot

Cosmos governance bot that prints the proposals currently in voting period, or sends them to Slack.

## Installation

Python 3.9+ is required.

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

### Chains

`chains.json` maps each chain to its REST (LCD) endpoint:

```
{
    "cosmos": "https://cosmos-api.polkachu.com",
    "osmosis": "https://osmosis-api.polkachu.com"
}
```

- The key is the chain name used by Mintscan in its URLs (`https://www.mintscan.io/<name>`).
- The default endpoints are the public ones from [Polkachu](https://polkachu.com). You can use your
  own node, or another one from the [chain registry](https://github.com/cosmos/chain-registry).

## Run

Print the active proposals:

`python app.py`

Send them to Slack instead:

`python app.py --slack`

Nothing is sent to Slack without `--slack`, even if `SLACK_WEBHOOK_URL` is set. Each run sends all the active proposals, and nothing if there are none. To get a daily summary at
9:00, use cron:

```
0 9 * * * SLACK_WEBHOOK_URL='https://hooks.slack.com/services/...' /path/to/.venv/bin/python /path/to/app.py --slack
```

The exit code is 1 if a chain could not be read or if Slack refused the message. The other chains
are still reported when one fails.

## HTTP API

`python api.py` serves the proposals as JSON on http://127.0.0.1:8000. Use `--host` and `--port` to
change the address. It needs no Slack webhook.

| Path | Description |
| --- | --- |
| `/proposals` | Proposals in voting period on all chains. Chains that failed are listed in `errors` |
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
docker run --rm -e SLACK_WEBHOOK_URL cosmos-governance-bot app.py --slack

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

It needs Python 3.11+. With [uv](https://docs.astral.sh/uv/) installed, Claude Code picks it up from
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

To run all the tests, including the MCP ones (Python 3.11+):

```
pip install -r requirements-mcp.txt
python -m unittest
```

With only `requirements.txt`, the MCP tests are skipped. GitHub Actions runs everything on each pull
request, and checks the Docker image.
