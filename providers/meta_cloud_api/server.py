"""Meta webhook routes for the existing Nexa aiohttp application."""
import json
import os

from aiohttp import web

from .webhook import verify_signature, verify_challenge, extract_events


async def verify(request):
    params = request.query

    if not verify_challenge(params):
        raise web.HTTPForbidden(text="Webhook verification failed")

    return web.Response(text=params.get("hub.challenge", ""))


async def receive(request):
    raw = await request.read()

    signature = request.headers.get("X-Hub-Signature-256", "")
    if not verify_signature(raw, signature):
        raise web.HTTPUnauthorized(text="Invalid webhook signature")

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise web.HTTPBadRequest(text="Invalid JSON")

    events = extract_events(payload)

    # The Core integration will register this callback.
    callback = request.app.get("nexa_meta_callback")
    if callback:
        for event in events:
            await callback(event)

    return web.json_response({"received": True})


def register_meta_webhook(app, callback=None):
    app["nexa_meta_callback"] = callback
    app.router.add_get("/webhook/meta", verify)
    app.router.add_post("/webhook/meta", receive)
