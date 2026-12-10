"""
One-time helper for putting the board online on Render. Run it on your Mac, in Terminal:

    .venv/bin/python render_setup.py

It does three things, all on your Mac (nothing is uploaded by this script):
  1. Makes a SEPARATE Telegram login for the online board. Telegram sends you a code.
     (A separate login means the Mac and Render never share one, which Telegram blocks.)
     It shows in Telegram under Settings -> Devices as "NAS100 Signal Board (Render)".
  2. Makes a strong password for the online board (or you type your own).
  3. Copies each value to the clipboard, one at a time, so you can paste it into Render.

Never send these values to anyone. TELEGRAM_SESSION works like a login to your Telegram.
"""
import asyncio
import getpass
import os
import secrets
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")


def copy(text):
    subprocess.run(["pbcopy"], input=text.encode(), check=True)


async def make_session(api_id, api_hash):
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    client = TelegramClient(StringSession(), int(api_id), api_hash,
                            device_model="NAS100 Signal Board (Render)", app_version="1.0")
    print("\nStep 1 of 3 — a separate Telegram login for the online board")
    print("Telegram sends a code to your Telegram app. Type it here only; never give it to anyone.\n")
    await client.start(
        phone=lambda: input("  Your phone number with country code (e.g. +46701234567): ").strip(),
        code_callback=lambda: input("  The login code from Telegram: ").strip(),
        password=lambda: getpass.getpass("  Your Telegram two-step password (hidden while typing): "),
        max_attempts=3,
    )
    me = await client.get_me()
    value = client.session.save()
    await client.disconnect()
    print("  Done — logged in as %s." % (me.first_name or "you"))
    return value


def main():
    api_id = (os.getenv("TELEGRAM_API_ID") or "").strip()
    api_hash = (os.getenv("TELEGRAM_API_HASH") or "").strip()
    finnhub = (os.getenv("FINNHUB_API_KEY") or "").strip()
    if not (api_id and api_hash):
        sys.exit("TELEGRAM_API_ID and TELEGRAM_API_HASH are missing in .env — add them first (README.txt, Part 2).")

    session = asyncio.run(make_session(api_id, api_hash))

    print("\nStep 2 of 3 — a password for the online board")
    typed = getpass.getpass("  Type your own password, or just press Enter to make a strong one: ").strip()
    password = typed or secrets.token_urlsafe(15)
    if not typed:
        print("  Your board password is:  %s" % password)
        print("  Save it now in the Passwords app (or Keychain). You need it to open the online board.")

    print("\nStep 3 of 3 — copy each value into Render")
    print("  Render shows a box for each name below. For each one: press Enter here,")
    print("  then click the matching box in Render and paste (Command + V).\n")
    values = [("TELEGRAM_API_ID", api_id), ("TELEGRAM_API_HASH", api_hash),
              ("TELEGRAM_SESSION", session), ("BOARD_PASSWORD", password)]
    if finnhub:
        values.append(("FINNHUB_API_KEY", finnhub))
    for name, value in values:
        input("  Press Enter to copy %s ..." % name)
        copy(value)
        print("    Copied. Paste it into the %s box in Render." % name)
    if not finnhub:
        print("\n  FINNHUB_API_KEY: you have none yet — leave that box empty in Render (trades show UNKNOWN),")
        print("  or get a free key at finnhub.io and paste it there.")
    copy("")
    print("\nAll done. The clipboard has been cleared.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
