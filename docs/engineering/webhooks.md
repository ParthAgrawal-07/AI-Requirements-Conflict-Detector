# Alerts to other apps

A project can tell other apps when something happens in it (FR-69, ADR-53). A project manager sets this up under
**Project settings → Alerts to other apps**: which app, its address, and which events. **Send a test** says at once
whether the message arrived, and **Messages** shows the latest 50.

## What is sent

| Event | When |
|---|---|
| `change_request.opened`, `.reviewed`, `.merged`, `.closed` | A change request is opened for review, approved or sent back, merged, closed or withdrawn. A draft is not announced, and neither is a review that only comments |
| `analysis.finished` | A document's analysis is done, or a single requirement's when something was found in it |
| `document.failed` | A document could not be processed, after every retry |
| `finding.confirmed`, `.dismissed`, `.escalated`, `.reopened` | A person decided a finding |
| `issue.opened`, `.closed`, `.reopened` | Also when the analysis does it |
| `baseline.frozen`, `srs.published` | |

A message names people, printed IDs, states and counts. It never contains the text of a requirement, an issue or a
comment (CR-04), nor a file name, and a protected requirement is only called "a protected requirement". The link opens
the subject in CohereSpace, where the usual permissions apply.

## Slack, Teams and Discord

Create an incoming webhook in the app and paste its address. The message is one line and a link, in the form each of them
reads. Mattermost and Rocket.Chat read Slack's form: choose Slack.

## Your own app

Choose **Another app**. It gets a `POST` with this JSON:

```json
{
  "id": "6f0e9c1e-6b0f-4d9e-9f0e-0c5a4d0f7a11",
  "type": "change_request.merged",
  "created_at": "2026-12-24T10:00:00+00:00",
  "title": "Riya merged RCR-3 on REQ-014",
  "url": "https://app.example.com/w/…/p/…/changes/…",
  "project": { "id": "…", "name": "Clinic portal" },
  "actor": { "id": "…", "name": "Riya" },
  "subject": { "type": "change_request", "id": "…", "key": "RCR-3" },
  "data": { "number": 3, "status": "merged", "decision": null }
}
```

`actor` is `null` when the analysis or a rule did it. New keys may be added; ignore what you do not know.

**Check the signature.** The headers `webhook-id`, `webhook-timestamp` and `webhook-signature` follow
[Standard Webhooks](https://www.standardwebhooks.com/), which has libraries for most languages. By hand, in Python:

```python
import base64, hashlib, hmac, time

def is_genuine(secret: str, headers, body: bytes) -> bool:  # body: the raw bytes, before parsing
    stamp = headers["webhook-timestamp"]
    if abs(time.time() - int(stamp)) > 300:
        return False
    key = base64.b64decode(secret.removeprefix("whsec_"))
    signed = f"{headers['webhook-id']}.{stamp}.".encode() + body
    wanted = "v1," + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(wanted, headers["webhook-signature"])
```

**Answer quickly** with any 2xx status, within five seconds, and do the work afterwards.

**Expect a message twice.** It has the same `webhook-id` each time. Messages of one app go out in the order things
happened, except for one that somebody sends again by hand.

## When it does not arrive

| Answer | What happens |
|---|---|
| None, `408`, `425`, `429`, `5xx` | Tried again after 30 seconds, then 2, 8 and 32 minutes, 2 and 8 hours. `Retry-After` in seconds is respected. Later messages wait behind it |
| Anything else, also a redirect | Given up at once |

After five messages in a row that were given up the alert is switched off and says why. Switching it on again does not send
what was missed; **Send again** does, one by one. Messages are deleted after 30 days.

## For operators

* **Celery beat and a worker on the default queue must run**: `webhooks.deliver` every 10 seconds, `webhooks.forget_old`
  every hour. The queue is the table `webhook_deliveries`, so a restart loses nothing.
* **Only public `https` addresses on port 443 or 8443 are called.** The name is resolved and checked at every sending, and
  the connection goes to the address that was checked, so nobody can point the server at the private network.
  `WEBHOOK_INTERNAL_HOSTS` lists the exceptions, for example a chat server in the same network. Any project manager can
  then send messages to those hosts, on any port.
* **Addresses are stored encrypted, signing secrets are not stored.** Both depend on `JOIN_CODE_PEPPER`. After changing it,
  every address must be entered again and every signing secret replaced.
