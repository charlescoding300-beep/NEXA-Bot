from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DATABASE = DATA / "agent.db"

AGENT_NAME = "Nexa"
AGENT_ENABLED = True
OWNER_ONLY = True
REQUIRE_CONFIRMATION = True

DATA.mkdir(parents=True, exist_ok=True)
