"""
Telegram login helper. You normally don't need this: the app asks for your
login itself the first time you start it.

  python3 login.py           log in (or check you are logged in)
  python3 login.py --reset   log this Mac out of Telegram and delete the login file
"""
import sys

import app
import telegram_reader

if __name__ == "__main__":
    problem = app.TG.problem()
    if problem:
        print("%s: %s" % (problem[1], problem[2]))
        sys.exit(1)
    if "--reset" in sys.argv or "--logout" in sys.argv:
        telegram_reader.logout(app.TG)
        print("Logged out. Start the app again to log in fresh.")
    else:
        ok, message = telegram_reader.interactive_login(app.TG)
        print(message)
        sys.exit(0 if ok else 1)
