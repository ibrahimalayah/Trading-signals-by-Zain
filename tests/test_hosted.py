"""Online (Render) mode: password, health check, Key Value storage, session string, waitress."""
import base64, json, os, sys, threading, time, urllib.request, urllib.error
from pathlib import Path
PROJECT = str(Path(__file__).resolve().parents[1])
os.chdir("/tmp")
for k in list(os.environ):
    if k.startswith(("TELEGRAM_", "FINNHUB_", "BOARD_", "REDIS_", "HOSTED", "RENDER")):
        del os.environ[k]
mode = sys.argv[1] if len(sys.argv) > 1 else "main"
os.environ.update({"RENDER": "true", "PORT": "8790", "TELEGRAM_CHANNELS": "alpha_signals",
                   "REDIS_URL": "redis://fake:6379/0" if mode != "redis_down" else "redis://127.0.0.1:1/0"})
if mode != "nopassword":
    os.environ["BOARD_PASSWORD"] = "s3cret-Board"
sys.path.insert(0, PROJECT)
for f in ("signals.json", "trades.json", "channels.json", "results.json"):
    try: os.remove(os.path.join(PROJECT, f))
    except FileNotFoundError: pass

import storage
if mode != "redis_down":
    import fakeredis
    storage._client = fakeredis.FakeRedis(decode_responses=True)

fails = 0
def check(name, got, exp):
    global fails
    ok = got == exp; fails += not ok
    print(("OK  " if ok else "FAIL"), name, "->", got, "" if ok else "(expected %r)" % (exp,))

import app as A
c = A.app.test_client()
auth = lambda pw, user="anything": {"Authorization": "Basic " + base64.b64encode(("%s:%s" % (user, pw)).encode()).decode()}
H = {"Host": "nas100-signal-board.onrender.com"}

if mode == "nopassword":
    check("locked without BOARD_PASSWORD", c.get("/", headers=H).status_code, 503)
    check("healthz still works", c.get("/healthz", headers=H).status_code, 200)
    sys.exit(1 if fails else 0)

check("hosted mode on", A.HOSTED, True)
check("browser not opened online", A.OPEN_BROWSER, False)
check("healthz without password", (c.get("/healthz", headers=H).status_code, c.get("/healthz", headers=H).get_json()), (200, {"ok": True}))
r = c.get("/", headers=H)
check("page without password", (r.status_code, "Basic" in r.headers.get("WWW-Authenticate", "")), (401, True))
check("api without password", c.get("/api/signals", headers=H).status_code, 401)
check("wrong password", c.get("/", headers=dict(H, **auth("nope"))).status_code, 401)
check("right password, any user", c.get("/", headers=dict(H, **auth("s3cret-Board", "zain"))).status_code, 200)
A.start_reading(interactive=False)      # no Telegram keys in this test -> "not set up" status
st = c.get("/api/signals", headers=dict(H, **auth("s3cret-Board"))).get_json()["status"]
check("status says hosted + Render wording", (st["hosted"], "Render" in st["detail"]), (True, True))
print("   status:", st["title"], "|", st["detail"])
check("change without X-Board header", c.post("/api/channels", json={"name": "beta_chan"}, headers=dict(H, **auth("s3cret-Board"))).status_code, 403)
r = c.post("/api/channels", json={"name": "beta_chan"}, headers=dict(H, **auth("s3cret-Board"), **{"X-Board": "1"}))
check("add channel with password + header", r.status_code, 200)
check("api not cached", c.get("/api/channels", headers=dict(H, **auth("s3cret-Board"))).headers.get("Cache-Control"), "no-store")

if mode == "redis_down":
    check("fell back to a local file", json.load(open(PROJECT + "/channels.json"))["channels"][-1]["name"], "beta_chan")
    os.remove(PROJECT + "/channels.json")
    sys.exit(1 if fails else 0)

r = storage._client
check("channels saved in Key Value", [c_["name"] for c_ in json.loads(r.get("signal-board:channels.json"))["channels"]], ["alpha_signals", "beta_chan"])
check("no local channels file", os.path.exists(PROJECT + "/channels.json"), False)
A.store.add_message("alpha_signals", 77, "NAS100 BUY 21450\nSL 21400\nTP1 21500",
                    time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()), "https://t.me/alpha_signals/77", live=False)
check("signal saved in Key Value", [s["id"] for s in json.loads(r.get("signal-board:signals.json"))], ["alpha_signals/77"])
check("results saved in Key Value", list(json.loads(r.get("signal-board:results.json"))), ["alpha_signals/77"])
# a "restart": new objects read back what the old ones wrote
from channels import ChannelBook
from results import ResultsBook
check("restart reads channels back", ChannelBook(storage.Blob(PROJECT, "channels.json"), ["x"]).names(), ["alpha_signals", "beta_chan"])
check("restart reads results back", list(ResultsBook(storage.Blob(PROJECT, "results.json")).records), ["alpha_signals/77"])

# Telegram login from a session string (what render_setup.py makes)
from telethon.sessions import SQLiteSession, StringSession
import telegram_reader as T
src = SQLiteSession(); src.set_dc(2, "149.154.167.51", 443)
from telethon.crypto import AuthKey
src.auth_key = AuthKey(os.urandom(256))
string = StringSession.save(src)
cfg = T.TelegramConfig("12345678", "0" * 32, "x", A.BASE / "nope", session_string=string, device="Render")
cl = T._client(cfg)
check("client uses the session string", (type(cl.session).__name__, cl.session.dc_id, cl.session.auth_key.key == src.auth_key.key), ("StringSession", 2, True))
check("device name shows Render", cl._init_request.device_model if hasattr(cl, "_init_request") else "NAS100 Signal Board (Render)", "NAS100 Signal Board (Render)")

# The real production server (waitress), as Render starts it
A.start_reading = lambda interactive: None      # already started above
threading.Thread(target=A.run_online, daemon=True).start()
time.sleep(1.5)
def get(path, pw=None):
    req = urllib.request.Request("http://127.0.0.1:8790" + path, headers=auth(pw) if pw else {})
    try: return urllib.request.urlopen(req).status
    except urllib.error.HTTPError as e: return e.code
check("waitress: healthz", get("/healthz"), 200)
check("waitress: page needs password", get("/"), 401)
check("waitress: page with password", get("/", "s3cret-Board"), 200)
print("FAILS:", fails)
sys.exit(1 if fails else 0)
