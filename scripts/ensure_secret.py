from pathlib import Path
import os
import secrets


ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"

if not ENV_FILE.exists():
    raise SystemExit("Missing .env. Run scripts/setup.sh first.")

lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
found = False
for index, line in enumerate(lines):
    if line.startswith("SECRET_KEY="):
        found = True
        if not line.partition("=")[2].strip().strip("'\""):
            lines[index] = f"SECRET_KEY={secrets.token_hex(32)}"
        break
if not found:
    lines.append(f"SECRET_KEY={secrets.token_hex(32)}")

temporary = ENV_FILE.with_suffix(".env.tmp")
temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
os.chmod(temporary, 0o600)
os.replace(temporary, ENV_FILE)
