from getpass import getpass
from pathlib import Path
import os

from werkzeug.security import generate_password_hash


ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"

if not ENV_FILE.is_file():
    raise SystemExit("Missing .env. Run scripts/setup.sh first.")

password = getpass("Initial administrator password (minimum 12 characters): ")
confirmation = getpass("Confirm administrator password: ")
if not 12 <= len(password) <= 256:
    raise SystemExit("Password must contain at least 12 characters.")
if password != confirmation:
    raise SystemExit("Passwords did not match.")
if "\n" in password or "\r" in password or "'" in password:
    raise SystemExit("For safe .env storage, the password may not contain quotes or newlines.")

lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
for index, line in enumerate(lines):
    if line.startswith("ADMIN_INITIAL_PASSWORD="):
        lines[index] = f"ADMIN_INITIAL_PASSWORD='{password}'"
        break
else:
    lines.append(f"ADMIN_INITIAL_PASSWORD='{password}'")

temporary = ENV_FILE.with_suffix(".env.tmp")
temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
os.chmod(temporary, 0o600)
os.replace(temporary, ENV_FILE)
print("Initial administrator password saved in the ignored, mode-0600 .env file.")
