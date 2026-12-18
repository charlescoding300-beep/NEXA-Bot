BOT_NAME = "𝙽𝚎𝚡𝚊"
COMPANY = "ZEN-X"
PREFIX = "."
OWNERS = []            # e.g. ["2348012345678"]

# Health port + self-ping
HEALTH_HOST = "0.0.0.0"
HEALTH_PORT = 10000
PING_MINUTES = 4

CORE_HOST = "127.0.0.1"
CORE_PORT = 18789

# Main Baileys engine. "auto" = use whatever is installed.
FORK = "baileys-v7"

# Gateways = files in the main folder (telegram.py). Add "web" later for the website.
GATEWAYS = ["telegram"]

# ---- speed / stability (every number is per WhatsApp session) ----
QUICK_LANE = 8          # commands one bot runs at the same time
HEAVY_LANE = 2          # heavy commands (downloads, media, AI) at the same time
QUEUE_MAX = 200         # waiting commands before the bot says "busy"
COMMAND_TIMEOUT = 60    # seconds, normal commands
HEAVY_TIMEOUT = 300     # seconds, heavy commands
GROUP_META_TTL = 60     # seconds a group's info is cached
GROUP_META_TIMEOUT = 8  # seconds before giving up on fetching group info
LOOP_WARN_MS = 120

# Auto RAM guard: exits (so pm2/systemd restarts it cleanly) when python + driver use too much.
# On a phone (Termux) there is nothing to restart it, so set this to False there.
RAM_GUARD = True
MAX_RAM_MB = None       # None = detect host RAM automatically
MEM_RESERVE_MB = None   # None = keep 12% of host RAM free for the OS

# ---- Telegram: limits per user (the owner has no limits) ----
TG_MAX_NUMBERS = 3      # numbers one person may link
TG_PAIR_COOLDOWN = 60   # seconds between two code requests
TG_PAIR_PER_HOUR = 6    # code requests per hour
TG_NOTIFY_NEW_USERS = True

# ---- menu ----
OWNER_NAME = "ZEN-X"
VERSION = "1.0"
MENU_IMAGE = ""         # a link, or drop a picture at assets/menu.jpg
MENU_BUTTONS_ENABLED = True
MENU_BUTTONS = [
    ("url", "📢 FOLLOW OUR CHANNEL", "https://whatsapp.com/channel/0029Vb8U73N1yT211FynJ01n"),
    ("reply", "📍 PING", "ping"),
]
READ_MORE_CHARS = 4001

# ---- menu v2 ----
FOOTER_TEXT = "© 𝗭Ξ𝗡 𝗫"
PLATFORM_NAME = ""          # set once per host, e.g. "🐾 Katabump", and the menu always shows it

# nexa menu buttons v2
MENU_BUTTONS = [
    ("url", "📢 CHANNEL", "https://whatsapp.com/channel/0029Vb8U73N1yT211FynJ01n"),
    ("reply", "🏓 PING", "ping"),
]
MENU_BUTTONS_ENABLED = True
MENU_VIDEO_GIF = True
