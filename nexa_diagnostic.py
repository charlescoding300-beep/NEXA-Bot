from pathlib import Path
import os
import sys
import importlib.util

print("\n========== NEXA DIAGNOSTIC ==========")

print("Python:", sys.version)
print("Project:", Path.cwd())

for name in [
    "nexa_reaction_monitor.py",
    ".env",
    "driver.js",
    "index.py",
    "package.json"
]:
    p = Path(name)
    print(f"{name}: {'FOUND' if p.exists() else 'MISSING'}")

print("\n========== ENVIRONMENT ==========")

if Path(".env").exists():
    print(".env file exists")
    for line in Path(".env").read_text().splitlines():
        if line.startswith("NEXA_WEBHOOK_SECRET="):
            print("NEXA_WEBHOOK_SECRET: CONFIGURED")
else:
    print(".env file missing")

print("\n========== PYTHON MODULES ==========")

for module in ["requests", "dotenv"]:
    print(module, "INSTALLED" if importlib.util.find_spec(module) else "MISSING")

print("\n========== SCRIPT CHECK ==========")

script = Path("nexa_reaction_monitor.py")

if script.exists():
    try:
        compile(script.read_text(), str(script), "exec")
        print("Python syntax: OK")
    except Exception as e:
        print("Python syntax ERROR:", repr(e))

print("\n========== END ==========")
