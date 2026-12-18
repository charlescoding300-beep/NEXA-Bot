import re
from collections import OrderedDict

from lib.executor import SessionExecutor
from lib.settings import Settings


def digits(jid):
    """'2349011111111:5@s.whatsapp.net' / '123@lid' -> only the digits before @ and :"""
    return re.sub(r"\D", "", str(jid or "").split("@")[0].split(":")[0])


class Session:
    """Everything that belongs to ONE linked WhatsApp number. Nothing here is shared."""

    def __init__(self, number, defaults=None, **limits):
        self.number = number
        self.state = "connecting"
        self.me_ids = {number}                   # this bot's own ids (phone + lid)
        self.settings = Settings(number, defaults)
        self.executor = SessionExecutor(number, **limits)
        self.groups = {}                         # group jid -> (metadata, fetched_at)
        self.inflight = {}                       # group jid -> pending fetch (no duplicate fetches)
        self._seen = OrderedDict()               # recent message ids (duplicate receipts)

    def claim(self, msg_id):
        """True the first time this session sees a message id, False for duplicates."""
        if not msg_id:
            return True
        if msg_id in self._seen:
            return False
        self._seen[msg_id] = 1
        if len(self._seen) > 2000:
            self._seen.popitem(last=False)
        return True
