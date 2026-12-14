"""
Keeps the Mac running with the lid closed. No password needed.

    python3 keep_awake.py          # stay awake until you press Ctrl+C (or close the window)
    python3 keep_awake.py --watch 1234   # same, but stop by itself when program 1234 (the board) stops

How: macOS lets a running program ask "don't sleep when the lid closes" (the same request apps
like Amphetamine make). The request only lasts while this program runs — when it stops, the Mac
goes back to normal by itself. Nothing is changed permanently.

Safety: it only keeps the Mac awake while the charger is plugged in. On battery the Mac sleeps
as usual when you close the lid, so it can't run hot or empty in a bag.
"""
import ctypes
import ctypes.util
import os
import signal
import subprocess
import sys
import time

SET_CLAMSHELL_SLEEP = 12        # kPMSetClamshellSleepState (IOKit/pwr_mgt/IOPMLibDefs.h)
CHECK_SECONDS = 20


class LidSleep:
    """Talks to macOS power management (IOPMrootDomain)."""

    def __init__(self):
        self.iokit = ctypes.CDLL(ctypes.util.find_library("IOKit"))
        libc = ctypes.CDLL(None)
        self.iokit.IOServiceMatching.restype = ctypes.c_void_p
        self.iokit.IOServiceMatching.argtypes = [ctypes.c_char_p]
        self.iokit.IOServiceGetMatchingService.restype = ctypes.c_uint
        self.iokit.IOServiceGetMatchingService.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        self.iokit.IOServiceOpen.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
                                             ctypes.POINTER(ctypes.c_uint)]
        self.iokit.IOConnectCallScalarMethod.argtypes = [
            ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_uint64), ctypes.c_uint,
            ctypes.POINTER(ctypes.c_uint64), ctypes.POINTER(ctypes.c_uint)]
        service = self.iokit.IOServiceGetMatchingService(0, self.iokit.IOServiceMatching(b"IOPMrootDomain"))
        if not service:
            raise OSError("power management not found")
        self.conn = ctypes.c_uint(0)
        task = ctypes.c_uint.in_dll(libc, "mach_task_self_").value
        err = self.iokit.IOServiceOpen(service, task, 0, ctypes.byref(self.conn))
        if err:
            raise OSError("could not talk to power management (error %d)" % err)

    def allow(self, sleep_on_lid_close):
        """False = keep running with the lid closed. Returns True if macOS accepted it."""
        arg = ctypes.c_uint64(0 if sleep_on_lid_close else 1)
        count = ctypes.c_uint(0)
        return self.iokit.IOConnectCallScalarMethod(self.conn, SET_CLAMSHELL_SLEEP, ctypes.byref(arg), 1,
                                                    None, ctypes.byref(count)) == 0


def lid_close_sleeps():
    """What macOS itself says right now: True = closing the lid puts it to sleep. None = unknown."""
    try:
        out = subprocess.run(["ioreg", "-r", "-c", "IOPMrootDomain", "-d", "1"], capture_output=True,
                             text=True, timeout=10).stdout
    except Exception:
        return None
    for line in out.splitlines():
        if '"AppleClamshellCausesSleep"' in line:
            return line.strip().endswith("Yes")
    return None


def on_charger():
    try:
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return True
    return "AC Power" in out or "InternalBattery" not in out       # desktops have no battery


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def main():
    if sys.platform != "darwin":
        print("This is only for a Mac.")
        return 1
    watch = int(sys.argv[sys.argv.index("--watch") + 1]) if "--watch" in sys.argv else None
    quiet = "--quiet" in sys.argv        # no goodbye line (used when the board starts it)
    lid = LidSleep()
    # Also stop the Mac from dozing off by itself while nobody touches it (screen may still switch off).
    coffee = subprocess.Popen(["caffeinate", "-i", "-s", "-w", str(os.getpid())])
    state = {"awake": None}

    def stop(*_):
        lid.allow(True)
        coffee.terminate()
        if not quiet:
            print("\nBack to normal: the Mac sleeps again when you close the lid.")
        sys.exit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    last = time.time()
    while True:
        if watch and not alive(watch):
            stop()
        now = time.time()
        if now - last > CHECK_SECONDS + 45:      # the clock jumped: the Mac was asleep in between
            print("%s The Mac was asleep for %d min (until now).%s" % (
                time.strftime("%H:%M:%S"), round((now - last) / 60),
                " Lid-closed mode was on, so it does not work on this Mac: leave the lid open instead."
                if state["awake"] else ""), flush=True)
        last = now
        want_awake = on_charger()
        ok = lid.allow(not want_awake)
        if want_awake != state["awake"]:
            state["awake"] = want_awake
            if want_awake and ok:
                msg = ("Lid-closed mode is ON (charger connected): the board and MetaTrader 5 should keep running "
                       "when you close the lid.")
            elif want_awake:
                msg = "macOS refused lid-closed mode. Leave the lid open instead (the screen may go dark, that is fine)."
            else:
                msg = "On battery: the Mac will sleep when you close the lid. Plug in the charger to keep it running."
            print(time.strftime("%H:%M:%S ") + msg, flush=True)
        time.sleep(CHECK_SECONDS)

if __name__ == "__main__":
    sys.exit(main())
