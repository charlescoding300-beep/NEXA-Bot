"""Nexa command protection middleware."""
import hashlib
import logging
import time
from collections import OrderedDict, deque
from logging.handlers import RotatingFileHandler
from pathlib import Path


class NexaGuard:
    """Per-linked-number command rate limits and duplicate receipt protection."""

    def __init__(
        self,
        log_path,
        burst=30,
        window=10.0,
        cooldown=0.3,
        duplicate_ttl=900.0,
        max_entries=4096,
    ):
        self.burst = int(burst)
        self.window = float(window)
        self.cooldown = float(cooldown)
        self.duplicate_ttl = float(duplicate_ttl)
        self.max_entries = int(max_entries)

        self._events = {}
        self._last_command = {}
        self._seen = OrderedDict()
        self.logger = None

        if log_path is not None:
            try:
                path = Path(log_path)
                path.parent.mkdir(parents=True, exist_ok=True)

                tag = hashlib.sha1(
                    str(path.resolve()).encode("utf-8")
                ).hexdigest()[:12]

                logger = logging.getLogger("nexa.guard." + tag)
                logger.setLevel(logging.WARNING)
                logger.propagate = False

                if not logger.handlers:
                    handler = RotatingFileHandler(
                        str(path),
                        maxBytes=1_000_000,
                        backupCount=3,
                        encoding="utf-8",
                    )
                    handler.setFormatter(logging.Formatter(
                        "%(asctime)s %(levelname)s %(message)s"
                    ))
                    logger.addHandler(handler)

                self.logger = logger
            except Exception:
                # Logging failure must not disable the command checks.
                self.logger = None

    def _audit(self, session, sender, command, reason):
        if self.logger is None:
            return

        identity = hashlib.sha256(
            (session + "\0" + sender).encode("utf-8", "replace")
        ).hexdigest()[:12]

        try:
            self.logger.warning(
                "blocked command=%s identity=%s reason=%s",
                command,
                identity,
                reason,
            )
        except Exception:
            pass

    def _deny(self, session, sender, command, reason):
        self._audit(session, sender, command, reason)
        return False, reason

    def check(self, ctx, mod):
        now = time.monotonic()

        session = str(getattr(ctx, "session", "") or "unknown")
        sender = str(
            getattr(ctx, "sender", None)
            or getattr(ctx, "jid", None)
            or "unknown"
        )
        command = str(getattr(mod, "name", "unknown")).lower()

        # Bound and expire duplicate-message records.
        while self._seen:
            _, timestamp = next(iter(self._seen.items()))
            if now - timestamp <= self.duplicate_ttl:
                break
            self._seen.popitem(last=False)

        msg_id = str(getattr(ctx, "msg_id", None) or "")
        if msg_id:
            message_key = (session, sender, msg_id)

            if message_key in self._seen:
                return self._deny(
                    session, sender, command,
                    "Duplicate message ignored."
                )

            self._seen[message_key] = now

            while len(self._seen) > self.max_entries * 2:
                self._seen.popitem(last=False)

        # Each linked number and sender has an independent command window.
        user_key = (session, sender)
        events = self._events.setdefault(user_key, deque())

        while events and now - events[0] >= self.window:
            events.popleft()

        command_key = (session, sender, command)
        previous = self._last_command.get(command_key)

        if previous is not None:
            remaining = self.cooldown - (now - previous)
            if remaining > 0:
                return self._deny(
                    session, sender, command,
                    "Please wait {:.1f} seconds before repeating this command.".format(
                        remaining
                    )
                )

        if len(events) >= self.burst:
            remaining = max(
                1,
                int(self.window - (now - events[0]) + 0.999)
            )
            return self._deny(
                session, sender, command,
                "Command limit reached. Try again in about {} seconds.".format(
                    remaining
                )
            )

        events.append(now)
        self._last_command[command_key] = now

        if len(self._events) > self.max_entries:
            self._events.pop(next(iter(self._events)))

        if len(self._last_command) > self.max_entries:
            self._last_command.pop(next(iter(self._last_command)))

        return True, ""
