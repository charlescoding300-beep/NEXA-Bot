"""Multi-number registry for Nexa's official Meta Cloud API provider."""

import os
import re

from .client import MetaCloudAPI


class MetaRegistryError(RuntimeError):
    pass


class MetaCloudRegistry:
    """
    Supports multiple Meta business numbers.

    Each account has its own:
      - Meta phone-number ID
      - Nexa session number
      - Access token (account-specific or shared)
      - Graph API version
    """

    PREFIX = "META_ACCOUNT_"

    def __init__(self, environ=None):
        env = os.environ if environ is None else environ
        self.accounts = {}
        self.by_session = {}
        self.clients = {}

        pattern = re.compile(
            r"^META_ACCOUNT_([A-Z0-9_]+)_PHONE_NUMBER_ID$"
        )

        for variable, phone_id in env.items():
            match = pattern.fullmatch(variable)
            if not match:
                continue

            key = match.group(1)
            phone_id = str(phone_id).strip()

            session_number = str(
                env.get(f"{self.PREFIX}{key}_NEXA_SESSION", "")
            ).strip()

            token = (
                env.get(f"{self.PREFIX}{key}_ACCESS_TOKEN")
                or env.get("META_CLOUD_ACCESS_TOKEN")
                or ""
            ).strip()

            version = (
                env.get(f"{self.PREFIX}{key}_GRAPH_VERSION")
                or env.get("META_GRAPH_VERSION")
                or ""
            ).strip()

            if not phone_id.isdigit():
                raise MetaRegistryError(
                    f"{key}: invalid Meta phone-number ID"
                )

            if not session_number or not session_number.isdigit():
                raise MetaRegistryError(
                    f"{key}: NEXA_SESSION must be the Nexa session number"
                )

            if not token:
                raise MetaRegistryError(
                    f"{key}: access token is missing"
                )

            if not re.fullmatch(r"v\d+\.\d+", version):
                raise MetaRegistryError(
                    f"{key}: invalid or missing Graph API version"
                )

            if phone_id in self.accounts:
                raise MetaRegistryError(
                    "Duplicate Meta phone-number ID"
                )

            if session_number in self.by_session:
                raise MetaRegistryError(
                    "Duplicate Nexa session mapping"
                )

            account = {
                "key": key,
                "phone_number_id": phone_id,
                "session_number": session_number,
                "token": token,
                "graph_version": version,
            }

            self.accounts[phone_id] = account
            self.by_session[session_number] = account

    def phone_numbers(self):
        """Return configured sender numbers without exposing credentials."""
        return [
            {
                "key": account["key"],
                "phone_number_id": account["phone_number_id"],
                "session_number": account["session_number"],
            }
            for account in self.accounts.values()
        ]

    def account_for_phone_id(self, phone_id):
        return self.accounts.get(str(phone_id))

    def account_for_session(self, session_number):
        return self.by_session.get(str(session_number))

    def client_for_phone_id(self, phone_id):
        account = self.account_for_phone_id(phone_id)

        if account is None:
            raise MetaRegistryError(
                "No Meta account is configured for this phone-number ID"
            )

        key = account["phone_number_id"]

        if key not in self.clients:
            self.clients[key] = MetaCloudAPI(
                token=account["token"],
                phone_number_id=account["phone_number_id"],
                graph_version=account["graph_version"],
            )

        return self.clients[key]

    async def close(self):
        for client in list(self.clients.values()):
            await client.close()

        self.clients.clear()
