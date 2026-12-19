"""Talk to the USER's Chrome by process id, never by name.

Why (2026-12-14): omnichat-grup runs WhatsApp Web in a second Google Chrome —
the same /Applications/Google Chrome.app binary, started by puppeteer with its
own --user-data-dir. AppleScript's `tell application "Google Chrome"` then
reaches whichever instance macOS picks, and from ~14:25 that day it picked
omnichat's: every TikTok TH brand failed with "Executing JavaScript through
AppleScript is turned off", and the bots could not even see the Shopee/TikTok
tabs. omnichat needs that window, so instead of touching it every call here
goes through JXA's Application(<pid>), which pins one process.

The user's Chrome = the main Google Chrome process started WITHOUT
--user-data-dir / --remote-debugging / --headless (also how aha-price-guard's
crawler/applescript/chrome_target.py picks it). Override with AHA_CHROME_PID.

This file is kept identical in bottom-account-shopee-bot and tiktok-screenshot-bot.
"""
import json
import os
import re
import subprocess

CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
_FOREIGN = re.compile(r"--(user-data-dir|remote-debugging|headless|type=)")


def main_pid():
    if os.environ.get("AHA_CHROME_PID"):
        return int(os.environ["AHA_CHROME_PID"])
    out = subprocess.run(["ps", "-axww", "-o", "pid=,command="],
                         capture_output=True, text=True).stdout
    for line in out.splitlines():
        m = re.match(r"^\s*(\d+)\s+(.*)$", line)
        if not m or not m.group(2).startswith(CHROME_BIN):
            continue
        if _FOREIGN.search(m.group(2)[len(CHROME_BIN):]):
            continue
        return int(m.group(1))
    return None


def jxa(body, args=None, timeout=120):
    """Run a JXA body with C = the user's Chrome and A = args. Returns stdout;
    raises RuntimeError on failure (same contract as the old osa())."""
    a = dict(args or {})
    a["__pid"] = main_pid()
    src = ("function run(argv) { const A = JSON.parse(argv[0]);"
           " const C = A.__pid ? Application(A.__pid) : Application('Google Chrome');"
           " const norm = v => v === undefined || v === null ? '' : String(v);\n"
           + body + "\n}")
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", src, json.dumps(a)],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"osascript: {r.stderr.strip()[:200]}")
    return r.stdout.strip()


def activate():
    jxa("C.activate(); return 'ok';", timeout=15)


def front_js(code, timeout=120):
    return jxa("return norm(C.windows[0].activeTab.execute({javascript: A.js}));",
               {"js": code}, timeout)


def front_url():
    return jxa("return norm(C.windows[0].activeTab.url());", timeout=20)


def set_front_url(url):
    jxa("C.windows[0].activeTab.url = A.u; return 'ok';", {"u": url}, timeout=20)


def focus_host(host):
    """Raise the first tab whose URL contains host (window to front, tab active,
    Chrome activated). True if one was found."""
    return jxa("""
      const ws = C.windows();
      for (let w = 0; w < ws.length; w++) {
        const ts = ws[w].tabs();
        for (let t = 0; t < ts.length; t++) {
          if (String(ts[t].url()).includes(A.h)) {
            ws[w].activeTabIndex = t + 1;
            ws[w].index = 1;
            C.activate();
            return 'ok';
          }
        }
      }
      return '';""", {"h": host}, timeout=30) == "ok"


def close_tabs(host):
    jxa("""
      const ws = C.windows();
      for (let w = 0; w < ws.length; w++) {
        const ts = ws[w].tabs();
        for (let t = ts.length - 1; t >= 0; t--)
          if (String(ts[t].url()).includes(A.h)) ts[t].close();
      }
      return 'ok';""", {"h": host}, timeout=30)


def new_tab(url):
    """Open url in a new tab of the front window, window raised, Chrome active."""
    jxa("""
      C.activate();
      const w = C.windows[0];
      w.tabs.push(C.Tab({url: A.u}));
      w.activeTabIndex = w.tabs.length;
      w.index = 1;
      return 'ok';""", {"u": url}, timeout=30)


def set_bounds(l, t, r, b):
    jxa("C.windows[0].bounds = {x: A.l, y: A.t, width: A.r - A.l, height: A.b - A.t};"
        " return 'ok';", {"l": l, "t": t, "r": r, "b": b}, timeout=20)


def get_bounds():
    """'l, t, r, b' — the format the old AppleScript `get bounds` printed."""
    return jxa("const b = C.windows[0].bounds();"
               " return [b.x, b.y, b.x + b.width, b.y + b.height].join(', ');", timeout=20)


def frontmost_is_mine():
    """True when the frontmost app is THIS Chrome process. lsappinfo's name check
    alone cannot tell omnichat's Chrome apart — same name, different pid."""
    pid = main_pid()
    asn = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True,
                         timeout=10).stdout.strip()
    if not asn or not pid:
        return False
    out = subprocess.run(["lsappinfo", "info", "-only", "pid", asn],
                         capture_output=True, text=True, timeout=10).stdout
    m = re.search(r"(\d+)\s*$", out.strip())
    return bool(m) and int(m.group(1)) == pid
