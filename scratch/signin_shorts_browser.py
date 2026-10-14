"""Open the Shorts Edge window (its own profile) at ChatGPT so Boss can sign in once.

Run while Veronica is NOT making a Short, sign in to ChatGPT (and Google/YouTube
if asked), then close the Edge window. The sign-in is kept in the profile.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from veronica.content import shorts_service as s

sess = s._get_browser()
s._goto(sess, s._CHATGPT_URL)
print("Sign in to ChatGPT in the Edge window that just opened, then close that window.")
try:
    while sess.is_running:
        time.sleep(2)
except KeyboardInterrupt:
    s._close_browser()
print("Done - the Shorts profile keeps the sign-in.")
