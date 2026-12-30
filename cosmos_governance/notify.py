"""Send messages to Slack and Telegram."""
import sys

import requests

TIMEOUT = 30  # seconds
TELEGRAM_API = "https://api.telegram.org"


def post_to_slack(webhook_url, message):
    response = requests.post(webhook_url, json={"text": message}, timeout=TIMEOUT)
    if response.status_code != 200:
        raise RuntimeError(f"error {response.status_code}: {response.text}")


def post_to_telegram(token, chat_id, messages):
    for message in messages:
        response = requests.post(f"{TELEGRAM_API}/bot{token}/sendMessage", timeout=TIMEOUT, json={
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        })
        if response.status_code != 200:
            raise RuntimeError(f"error {response.status_code}: {response.text}")


def notify(name, post, *args):
    """Send with a post_to_* function and return whether it worked."""
    try:
        post(*args)
    except requests.RequestException as e:
        # The exception text contains the URL, which includes the webhook or token secret
        print(f"Error posting to {name}: {type(e).__name__}", file=sys.stderr)
        return False
    except RuntimeError as e:
        print(f"Error posting to {name}: {e}", file=sys.stderr)
        return False
    print(f"Sent the active proposals to {name}.")
    return True
