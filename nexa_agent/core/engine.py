import re

class NexaEngine:
    def understand(self, message):
        text = message.strip()

        patterns = [
            (r"^(?:help|menu|what can you do)\??$", "help"),
            (r"^(?:status|system status|how are you)\??$", "status"),
            (r"^(?:list|show|get) (?:my )?(?:whatsapp )?(?:numbers|accounts|sessions)$", "accounts"),
            (r"^(?:show|list) (?:my )?recipients$", "recipients"),
            (r"^(?:cancel|stop)$", "cancel"),
        ]

        for pattern, action in patterns:
            if re.match(pattern, text, re.I):
                return {"action": action, "arguments": {}}

        match = re.match(
            r"^(?:send|message)\s+(.+?)\s*:\s*(.+)$",
            text, re.I | re.S
        )
        if match:
            return {
                "action": "send",
                "arguments": {
                    "recipient": match.group(1).strip(),
                    "message": match.group(2).strip()
                }
            }

        match = re.match(
            r"^send\s+(?:to\s+)?all(?:\s+except\s+(.+?))?\s*:\s*(.+)$",
            text, re.I | re.S
        )
        if match:
            return {
                "action": "broadcast",
                "arguments": {
                    "exclude": match.group(1),
                    "message": match.group(2).strip()
                }
            }

        return {"action": "unknown", "arguments": {"text": text}}
