# aimm-pushover

[Pushover](https://pushover.net) notifications for
[AI Marketplace Monitor](https://github.com/BoPeng/ai-marketplace-monitor) (aimm).

aimm searches marketplaces for the items you describe, has an AI rate the listings it finds,
and tells you about the good ones. This plugin sends those alerts, and the daily digest, to the
Pushover app on your phone or desktop.

## Install

```bash
pip install aimm-pushover
```

## Set up Pushover

1. Create a Pushover account at <https://pushover.net> and install the Pushover app on your
   phone (or use its desktop client). Your **user key** is shown on your dashboard.
2. Create an application at <https://pushover.net/apps/build> (any name, e.g. "AI Marketplace
   Monitor"). Its **API token** is what aimm sends with.
3. Put the token in an environment variable, e.g. `export PUSHOVER_API_TOKEN=...`. The config
   names it as `${PUSHOVER_API_TOKEN}`; never write the token itself in a config file.

## Configure

```toml
[notification.pushover]
type = "pushover"
pushover_api_token = "${PUSHOVER_API_TOKEN}"

[user]
pushover_user = "uQiRzpo4DXghDmr9QzzfQu27cmVRsG"   # your user key, or a group key
```

The token is how messages are sent, so it belongs in the `[notification.*]` section (of the
base config, if you run several tenants: a tenant file may not set a secret). The user key says
who receives, so it belongs in `[user]`; a section may set its own `pushover_user` to send to
someone else.

| Option | Where | Meaning |
| --- | --- | --- |
| `pushover_api_token` | `[notification.*]` | Your application's API token (secret: use `${VAR}`). |
| `pushover_user` | `[user]` | Your user key, or a delivery group's key. |
| `message_format` | either | `markdown` (default), sent as Pushover's HTML: bold titles, links; or `plain_text`. |

Every option aimm's channels share works too: `with_description`, `max_retries`,
`retry_delay`, `rate_limit_enabled`, and `digest_at` for a daily digest.

## In aimm's configure chat

With [aimm-configure](https://github.com/BoPeng/aimm-configure) installed, the chat checks a
user key with `pushover.validate_user` before it sets `pushover_user` (and says which devices
will show the alerts), and `pushover.send_test` sends a test notification once you agree.

## What you receive

- One notification for each batch of listings, titled e.g. "Found 2 new bikes from facebook".
  Tapping it opens the first listing.
- Pushover takes at most 1024 characters a message: a longer one is sent in parts
  ("(1/2)", "(2/2)"), each with as many whole listings as fit. A listing longer than that is
  cut, as plain text.
- The daily digest (with `digest_at = "08:00"`) is aimm's short digest.

If Pushover refuses a message (a wrong token or user key, or the monthly quota used up), aimm
logs Pushover's error; it never logs the token.
