# cosmos governance bot

Cosmos governance bot that sends the proposals currently in voting period to Slack.

## Installation

Python 3.9+ is required.

```
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

## Configuration

### Slack

Create an [incoming webhook](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/)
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

Print the message without sending it (no webhook needed):

`python app.py --dry-run`

Send it to Slack:

`python app.py`

Each run sends all the active proposals, and nothing if there are none. To get a daily summary at
9:00, use cron:

```
0 9 * * * SLACK_WEBHOOK_URL='https://hooks.slack.com/services/...' /path/to/.venv/bin/python /path/to/app.py
```

The exit code is 1 if a chain could not be read or if Slack refused the message. The other chains
are still reported when one fails.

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

`python -m unittest`

The MCP tests are skipped unless `requirements-mcp.txt` is installed.

## TODO

- API to expose the proposals
- Docker image
