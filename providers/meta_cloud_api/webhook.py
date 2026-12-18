"""Meta webhook verification and notification parsing."""
import hashlib
import hmac
import json
import os


def verify_signature(raw_body, signature, app_secret=None):
    secret = app_secret or os.getenv("META_APP_SECRET")
    if not secret or not signature:
        return False

    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(expected, signature)


def verify_challenge(params, verify_token=None):
    expected = verify_token or os.getenv("META_WEBHOOK_VERIFY_TOKEN")

    return (
        bool(expected)
        and params.get("hub.mode") == "subscribe"
        and hmac.compare_digest(
            str(params.get("hub.verify_token", "")),
            str(expected),
        )
    )


def extract_events(payload):
    """Return incoming messages and status updates from a Meta webhook."""
    events = []

    if payload.get("object") != "whatsapp_business_account":
        return events

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})

            for message in value.get("messages", []):
                events.append({
                    "event": "message",
                    "phone_number_id": (
                        value.get("metadata", {}).get("phone_number_id")
                    ),
                    "sender": message.get("from"),
                    "message_id": message.get("id"),
                    "timestamp": message.get("timestamp"),
                    "type": message.get("type"),
                    "message": message,
                    "contacts": value.get("contacts", []),
                })

            for status in value.get("statuses", []):
                events.append({
                    "event": "status",
                    "status": status,
                    "phone_number_id": (
                        value.get("metadata", {}).get("phone_number_id")
                    ),
                })

    return events


def decode_payload(raw_body):
    return json.loads(raw_body.decode("utf-8"))
