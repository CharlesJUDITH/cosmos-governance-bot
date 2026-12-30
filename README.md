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
    "cosmos": "https://rest.cosmos.directory/cosmoshub",
    "osmosis": "https://rest.cosmos.directory/osmosis"
}
```

- The key is the chain name used by Mintscan in its URLs (`https://www.mintscan.io/<name>`).
- The default endpoints use the public [cosmos.directory](https://cosmos.directory) proxy, with the
  chain name from the [chain registry](https://github.com/cosmos/chain-registry). You can use your
  own node instead.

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

## Tests

`python -m unittest`

## TODO

- API to expose the proposals
- Docker image
