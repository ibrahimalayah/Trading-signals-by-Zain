"""
Telegram connection with Telethon.

Reads messages from one channel using YOUR Telegram account.
Read-only: it never sends messages, never joins channels and never trades.
"""
import asyncio
import getpass
import re
import threading
import time
from datetime import datetime, timezone


HISTORY_MESSAGES = 100     # read at start-up: fills today's list and the chart buttons (never traded)

class TelegramConfig:
    def __init__(self, api_id, api_hash, channel, session_path, poll_seconds=15,
                 session_string="", device="Mac"):
        self.api_id = (api_id or "").strip()
        self.api_hash = (api_hash or "").strip()
        self.channel = channel
        self.session_path = session_path            # Path without ".session" (used on the Mac)
        self.session_string = (session_string or "").strip()   # used online (TELEGRAM_SESSION)
        self.device = device
        self.poll_seconds = poll_seconds

    def problem(self):
        """A plain-language problem with the .env values, or None if they look fine."""
        if not self.api_id or not self.api_hash:
            return ("setup", "Not set up yet",
                    "Add TELEGRAM_API_ID and TELEGRAM_API_HASH to the .env file, then restart the app.")
        if not self.api_id.isdigit():
            return ("credentials", "API ID looks wrong",
                    "TELEGRAM_API_ID in .env must be only digits (for example 12345678).")
        if not re.fullmatch(r"[0-9a-fA-F]{32}", self.api_hash):
            return ("credentials", "API Hash looks wrong",
                    "TELEGRAM_API_HASH in .env must be 32 letters/numbers, copied from my.telegram.org.")
        return None

    def session_exists(self):
        return self.session_path.with_suffix(".session").exists()


class LoginNeeded(Exception):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _name(user):
    if user is None:
        return ""
    full = " ".join(x for x in (user.first_name, user.last_name) if x)
    return full or (("@" + user.username) if user.username else "your account")


def _client(cfg):
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    # Online there is no login file: the login comes from TELEGRAM_SESSION (made by render_setup.py).
    session = StringSession(cfg.session_string) if cfg.session_string else str(cfg.session_path)
    # device_model is what Telegram shows under Settings -> Devices
    return TelegramClient(session, int(cfg.api_id), cfg.api_hash,
                          device_model="NAS100 Signal Board (%s)" % cfg.device, app_version="1.0")


# --------------------------------------------------------------- login --
def interactive_login(cfg):
    """
    Runs in Terminal. If this Mac is not logged in yet, asks for phone number,
    login code and (if you use one) your two-step password.
    Returns (ok, message).
    """
    from telethon import errors

    async def run():
        client = _client(cfg)
        await client.connect()
        try:
            if await client.is_user_authorized():
                return True, "Already logged in as %s." % _name(await client.get_me())
            print("")
            print("  ---- One-time Telegram login ----")
            print("  Telegram will send a login code to your Telegram app (not by SMS).")
            print("  Type it here only. Never give this code to anyone else.")
            print("")
            await client.start(
                phone=lambda: input("  Your phone number with country code (e.g. +46701234567): ").strip(),
                code_callback=lambda: input("  The login code from Telegram: ").strip(),
                password=lambda: getpass.getpass("  Your Telegram two-step password (hidden while typing): "),
                max_attempts=3,
            )
            return True, "Logged in as %s." % _name(await client.get_me())
        finally:
            await client.disconnect()

    try:
        return asyncio.run(run())
    except errors.ApiIdInvalidError:
        return False, "Telegram rejected your API ID / API Hash. Check both values in .env (see README)."
    except errors.PhoneNumberInvalidError:
        return False, "That phone number was not accepted. Use the full number with +46 at the start."
    except (errors.PhoneCodeInvalidError, errors.PhoneCodeExpiredError):
        return False, "The login code was wrong or expired. Start the app again to get a new code."
    except errors.PasswordHashInvalidError:
        return False, "The two-step password was wrong. Start the app again to retry."
    except errors.FloodWaitError as e:
        return False, "Telegram says: too many tries. Wait %d minutes, then try again." % max(1, e.seconds // 60)
    except (KeyboardInterrupt, EOFError):
        return False, "Login cancelled."
    except (ConnectionError, OSError):
        return False, "Could not reach Telegram. Check your internet connection and try again."
    except Exception as e:  # anything else, shown in plain words
        return False, "Login failed: %s" % e


def logout(cfg):
    """Logs this Mac out of Telegram and deletes the session file."""
    async def run():
        client = _client(cfg)
        await client.connect()
        if await client.is_user_authorized():
            await client.log_out()          # also deletes the session file
        else:
            await client.disconnect()
    try:
        asyncio.run(run())
    except Exception:
        pass                                 # a broken login file is deleted below anyway
    f = cfg.session_path.with_suffix(".session")
    if f.exists():
        f.unlink()


# ------------------------------------------------------------ listening --
FOLLOWER_REFRESH = 6 * 3600     # update follower counts every 6 hours


class Reader:
    """
    Reads several channels with one Telegram login. Runs in a background thread.
    Also answers channel searches for the website (Telegram's own search).
    """

    def __init__(self, cfg, book, on_message, status, on_picture=None, picture_wanted=None):
        self.cfg, self.book, self.on_message, self.status = cfg, book, on_message, status
        self.on_picture = on_picture              # (channel, msg_id, image_bytes, context_text, posted_at, link)
        self.picture_wanted = picture_wanted      # (context_text) -> bool: is this picture worth reading?
        self.client = None
        self.loop = None
        self.pictures_done = set()
        self.last_text = {}                       # channel -> (time, text) of its last text message

    # ---- search (called from the website) ----
    def search(self, query, timeout=30):
        if self.client is None or self.loop is None:
            raise RuntimeError("Telegram is not connected yet.")
        fut = asyncio.run_coroutine_threadsafe(self._search(query), self.loop)
        return fut.result(timeout)

    async def _search(self, query):
        from telethon.tl.functions.contacts import SearchRequest
        from telethon.tl.types import Channel

        found = await self.client(SearchRequest(q=query, limit=50))
        out = []
        for c in found.chats:
            if not isinstance(c, Channel) or not c.username:
                continue
            out.append({"name": c.username, "title": c.title or c.username,
                        "followers": await self._followers(c, c.participants_count),
                        "kind": "channel" if c.broadcast else "group",
                        "scam": bool(c.scam or c.fake), "verified": bool(c.verified)})
        out.sort(key=lambda x: -(x["followers"] or 0))
        return out[:30]

    async def _followers(self, entity, known=None):
        if known:
            return known
        from telethon.tl.functions.channels import GetFullChannelRequest
        try:
            full = await self.client(GetFullChannelRequest(entity))
            return full.full_chat.participants_count
        except Exception:
            return None

    # ---- listening ----
    async def _listen(self):
        from telethon import errors, events, utils
        from telethon.tl.types import Channel

        cfg, book, status = self.cfg, self.book, self.status
        status("connecting", "Connecting…", "Connecting to Telegram…")
        client = _client(cfg)
        await client.connect()
        self.client, self.loop = client, asyncio.get_running_loop()
        try:
            if not await client.is_user_authorized():
                raise LoginNeeded()
            account = _name(await client.get_me())
            version = book.version
            names = book.names()
            if not names:
                status("warning", "No channels", "Add a channel in the Channels tab on the right.", account=account)

            # Open every channel. One bad channel never stops the others.
            entities = {}
            for name in names:
                status("connecting", "Connecting…", "Opening @%s…" % name, account=account)
                try:
                    ent = await client.get_entity(name)
                except errors.FloodWaitError:
                    raise
                except (ValueError, TypeError, errors.RPCError) as e:
                    book.update(name, status="error", error="Not found, or private")
                    continue
                if not isinstance(ent, Channel):
                    book.update(name, status="error", error="This is a person or bot, not a channel/group.")
                    continue
                entities[name] = ent
                book.update(name, title=ent.title or name, joined=not ent.left, status="ok", error="",
                            kind="channel" if ent.broadcast else "group",
                            scam=bool(ent.scam or ent.fake), verified=bool(ent.verified),
                            followers=await self._followers(ent, ent.participants_count))
            by_peer = {utils.get_peer_id(e): n for n, e in entities.items()}
            last_followers = time.time()

            def handle(name, m, live=True):
                if m is None:
                    return
                text = (m.raw_text or "").strip()
                link = "https://t.me/%s/%d" % (name, m.id)
                is_signal = bool(text) and self.on_message(name, m.id, m.raw_text, m.date.isoformat(), link, live)
                # Chart pictures: only new ones, only when the text around them talks about a trade.
                if getattr(m, "photo", None) and (name, m.id) not in self.pictures_done:
                    self.pictures_done.add((name, m.id))          # each picture is looked at once, ever
                    before = self.last_text.get(name)
                    context = text or (before[1] if before and (m.date - before[0]).total_seconds() < 600 else "")
                    if (live and not is_signal and self.on_picture
                            and (self.picture_wanted is None or self.picture_wanted(context))):
                        if not text:
                            self.last_text.pop(name, None)        # one text explains one picture, not every later one
                        asyncio.ensure_future(self._read_picture(client, name, m, context, link))
                if text and not getattr(m, "photo", None):
                    self.last_text[name] = (m.date, text)

            unjoined = [n for n, e in entities.items() if e.left]
            # Channels you joined send updates instantly; the others are checked in turn.
            check_every = max(cfg.poll_seconds, 3 * len(unjoined)) if unjoined else 60
            problems = len(names) - len(entities)

            def status_ok():
                if not names:
                    return
                parts = ["%d channel%s" % (len(entities), "" if len(entities) == 1 else "s")]
                if len(entities) - len(unjoined):
                    parts.append("%d instant" % (len(entities) - len(unjoined)))
                if unjoined:
                    parts.append("%d checked every %d s (join them in Telegram for instant)" % (len(unjoined), check_every))
                if problems:
                    parts.append("%d with a problem — see Channels tab" % problems)
                status("connected" if entities else "warning", "Connected" if entities else "No working channel",
                       "Listening as %s — %s" % (account, " · ".join(parts)),
                       account=account, last_check_at=_now(), check_every=check_every,
                       channels_ok=len(entities), channels_bad=problems)

            async def on_event(event):
                name = by_peer.get(event.chat_id)
                if name:
                    handle(name, event.message)
                    status_ok()

            if entities:
                chats = list(entities.values())
                client.add_event_handler(on_event, events.NewMessage(chats=chats))
                client.add_event_handler(on_event, events.MessageEdited(chats=chats))

            # Recent history so the list isn't empty (never announced).
            for name, ent in entities.items():
                for m in reversed(await client.get_messages(ent, limit=HISTORY_MESSAGES)):
                    handle(name, m, live=False)
            status_ok()

            last_full_check = time.time()
            while True:
                # Wait, but react quickly when channels are added or removed.
                for _ in range(int(check_every)):
                    await asyncio.sleep(1)
                    if book.version != version:
                        return "reload"
                if not client.is_connected():
                    status("warning", "Reconnecting…", "Lost the connection to Telegram. Reconnecting…",
                           account=account)
                    await client.connect()
                full = time.time() - last_full_check >= 60
                for name, ent in entities.items():
                    if ent.left or full:            # joined channels: safety check once a minute
                        for m in reversed(await client.get_messages(ent, limit=15)):
                            handle(name, m)
                if full:
                    last_full_check = time.time()
                if time.time() - last_followers > FOLLOWER_REFRESH:
                    for name, ent in entities.items():
                        book.update(name, followers=await self._followers(ent))
                    last_followers = time.time()
                status_ok()
        finally:
            self.client = None
            await client.disconnect()

    async def _read_picture(self, client, name, m, context, link):
        try:
            data = await client.download_media(m, file=bytes)
        except Exception as e:
            print("  Picture from @%s could not be downloaded: %s" % (name, e))
            return
        # The picture reader takes a few seconds: run it outside Telegram's loop.
        threading.Thread(target=self.on_picture, args=(name, m.id, data, context, m.date.isoformat(), link),
                         daemon=True).start()

    def run_forever(self):
        from telethon import errors

        status = self.status
        delay = 5
        while True:
            try:
                if asyncio.run(self._listen()) == "reload":
                    continue                     # channel list changed: reconnect right away
                delay = 5
            except LoginNeeded:
                if self.cfg.session_string:
                    status("error", "Login needed",
                           "Telegram did not accept TELEGRAM_SESSION (it may have been logged out). Make a new "
                           "one with render_setup.py on your Mac and paste it into Render (README.md).",
                           help="login")
                else:
                    status("error", "Login needed",
                           "This Mac is not logged in to Telegram. Stop the app (Control + C) and start it again "
                           "in Terminal — it will ask for your phone number and login code.", help="login")
                return
            except (errors.AuthKeyUnregisteredError, errors.SessionRevokedError, errors.AuthKeyDuplicatedError):
                status("error", "Logged out",
                       "Telegram ended this login (maybe from Settings → Devices). In Terminal run "
                       "python3 login.py --reset, then start the app again.", help="login")
                return
            except errors.ApiIdInvalidError:
                status("error", "Wrong API ID / API Hash",
                       "Telegram rejected the API ID or API Hash in .env. Copy them again from my.telegram.org.",
                       help="credentials")
                return
            except errors.UserDeactivatedBanError:
                status("error", "Account blocked", "Telegram has blocked this account from using the API.")
                return
            except errors.FloodWaitError as e:
                status("warning", "Waiting for Telegram",
                       "Telegram asked us to pause for %d seconds (too many requests). It will continue by "
                       "itself. Following fewer channels, or joining them, helps." % e.seconds)
                time.sleep(e.seconds + 1)
                continue
            except (ConnectionError, OSError, asyncio.TimeoutError):
                status("warning", "No connection",
                       "Can't reach Telegram. Check your internet. Trying again in %d s…" % delay)
            except Exception as e:
                status("warning", "Reconnecting…", "Telegram error: %s. Trying again in %d s…" % (str(e)[:150], delay))
            time.sleep(delay)
            delay = min(delay * 2, 60)
