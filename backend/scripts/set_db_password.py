"""Puts the database password that is on the clipboard into DATABASE_URL in backend/.env, then tests it.

Copy the password in the Supabase dashboard (nothing else), then run from backend/:
    python scripts/set_db_password.py
The password is never printed.
"""
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import psycopg

ENV = Path(__file__).resolve().parent.parent / ".env"

password = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
                          capture_output=True, text=True).stdout.strip()
if not 6 <= len(password) <= 100 or re.search(r"\s", password) or "://" in password:
    sys.exit("The clipboard does not hold a single password. Copy only the password and run this again.")

text = ENV.read_text(encoding="utf-8")
match = re.search(r"^DATABASE_URL=(\w+://[^:\s]+):.*@([^@\s]+)$", text, re.M)
if not match:
    sys.exit("No DATABASE_URL=postgresql://user:password@host line found in backend/.env.")
url = f"{match.group(1)}:{quote(password, safe='')}@{match.group(2)}"
ENV.write_bytes(text.replace(match.group(0), "DATABASE_URL=" + url).encode("utf-8"))
print(f"Saved a {len(password)}-character password to backend/.env. Testing the connection...")
try:
    with psycopg.connect(url, connect_timeout=20) as conn:
        print("CONNECTED. Employees in Supabase:", conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0])
except Exception as exc:
    reason = "Supabase rejected the password" if "password" in str(exc) else type(exc).__name__
    sys.exit(f"Saved, but the connection failed: {reason}.")
