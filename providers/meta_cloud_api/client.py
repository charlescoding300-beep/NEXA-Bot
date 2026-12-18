"""Official Meta WhatsApp Cloud API transport."""
import os
import re
import aiohttp


class MetaCloudAPIError(RuntimeError):
    pass


class MetaCloudAPI:
    def __init__(
        self,
        token=None,
        phone_number_id=None,
        graph_version=None,
        timeout=20,
    ):
        self.token = token or os.getenv("META_CLOUD_ACCESS_TOKEN")
        self.phone_number_id = (
            phone_number_id or os.getenv("META_PHONE_NUMBER_ID")
        )
        self.graph_version = (
            graph_version or os.getenv("META_GRAPH_VERSION")
        )

        if not self.token:
            raise MetaCloudAPIError("META_CLOUD_ACCESS_TOKEN is missing")
        if not self.phone_number_id:
            raise MetaCloudAPIError("META_PHONE_NUMBER_ID is missing")
        if not self.graph_version:
            raise MetaCloudAPIError("META_GRAPH_VERSION is missing")
        if not re.fullmatch(r"v\d+\.\d+", self.graph_version):
            raise MetaCloudAPIError("Invalid Meta Graph API version")

        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.endpoint = (
            f"https://graph.facebook.com/{self.graph_version}/"
            f"{self.phone_number_id}/messages"
        )
        self._session = None

    async def _get_session(self):
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(
                limit=50,
                limit_per_host=20,
                keepalive_timeout=30,
                ttl_dns_cache=300,
            )
            self._session = aiohttp.ClientSession(
                timeout=self.timeout,
                connector=connector,
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                },
            )
        return self._session

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    async def send(self, payload):
        session = await self._get_session()

        try:
            async with session.post(
                self.endpoint,
                json=payload,
            ) as response:
                try:
                    result = await response.json()
                except (ValueError, aiohttp.ContentTypeError):
                    result = {}

                if response.status not in (200, 201):
                    error = result.get("error", {})
                    message = error.get(
                        "message", "Meta API request failed"
                    )
                    raise MetaCloudAPIError(
                        f"Meta HTTP {response.status}: {message}"
                    )

                return result

        except aiohttp.ClientError as exc:
            raise MetaCloudAPIError(
                f"Meta connection failed: {type(exc).__name__}"
            ) from exc

    @staticmethod
    def _base(recipient):
        recipient = re.sub(r"\D", "", str(recipient))
        if not recipient:
            raise ValueError("A valid recipient number is required")
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
        }

    async def send_text(self, recipient, text, preview_url=False):
        if not text or not str(text).strip():
            raise ValueError("Message text cannot be empty")

        return await self.send({
            **self._base(recipient),
            "type": "text",
            "text": {
                "preview_url": bool(preview_url),
                "body": str(text),
            },
        })

    async def send_media(self, recipient, kind, url, caption=None):
        if kind not in ("image", "video", "document"):
            raise ValueError("Supported media: image, video, document")

        media = {"link": str(url)}
        if caption:
            media["caption"] = str(caption)

        return await self.send({
            **self._base(recipient),
            "type": kind,
            kind: media,
        })

    async def send_buttons(self, recipient, text, buttons, footer=None):
        if not 1 <= len(buttons) <= 3:
            raise ValueError("Meta supports 1 to 3 reply buttons")

        items = []
        for button in buttons:
            title = str(button["title"])
            button_id = str(button["id"])

            if not title.strip() or len(title) > 20 or not button_id.strip():
                raise ValueError("Invalid reply button title or ID")

            items.append({
                "type": "reply",
                "reply": {"id": button_id, "title": title},
            })

        interactive = {
            "type": "button",
            "body": {"text": str(text)},
            "action": {"buttons": items},
        }

        if footer:
            interactive["footer"] = {"text": str(footer)}

        return await self.send({
            **self._base(recipient),
            "type": "interactive",
            "interactive": interactive,
        })

    async def send_list(self, recipient, text, button, sections, footer=None):
        if not sections or len(sections) > 10:
            raise ValueError("Meta lists require 1 to 10 sections")

        interactive = {
            "type": "list",
            "body": {"text": str(text)},
            "action": {
                "button": str(button),
                "sections": sections,
            },
        }

        if footer:
            interactive["footer"] = {"text": str(footer)}

        return await self.send({
            **self._base(recipient),
            "type": "interactive",
            "interactive": interactive,
        })

    async def __aenter__(self):
        await self._get_session()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()
