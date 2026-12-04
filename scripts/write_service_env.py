from pathlib import Path
import os
import shlex


ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
OUTPUT = ROOT / ".service.env"
required = {"SECRET_KEY", "ADMIN_EMAIL", "ADMIN_INITIAL_PASSWORD"}
optional = {
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "SMTP_FROM",
    "SMTP_USE_TLS",
    "SMS_PROVIDER_URL",
    "SMS_PROVIDER_TOKEN",
}
values = {}

if not ENV_FILE.is_file():
    raise SystemExit("Missing .env.")

for raw_line in ENV_FILE.read_text(encoding="utf-8").splitlines():
    line = raw_line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    key, raw_value = line.split("=", 1)
    if key in required | optional:
        parsed = shlex.split(raw_value, comments=False, posix=True)
        values[key] = parsed[0] if parsed else ""

missing = sorted(key for key in required if not values.get(key))
if missing:
    raise SystemExit(f"Configure these values in .env first: {', '.join(missing)}")

values["DATA_DIR"] = "/var/lib/healthalert/data"
values["SESSION_COOKIE_SECURE"] = "false"


def systemd_quote(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


serialized = "".join(f"{key}={systemd_quote(values[key])}\n" for key in sorted(values))
OUTPUT.write_text(serialized, encoding="utf-8")
os.chmod(OUTPUT, 0o600)
