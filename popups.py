"""Known blocking popups, and how to recognise and dismiss them.

Why this exists: `shopee_ads_screenshot.is_popup_present()` only spots a popup
by its **dimmed dark backdrop** (r,g,b < 80 at three sample points). Plenty of
Shopee's popups have a LIGHT backdrop and are completely invisible to it —
verified 2026-09-21 on the "Rekomendasi Iklan" promo card, where all three
sample points read pure white while the card was plainly on screen. CLAUDE.md
records two more that slipped through the same way ("Bonus Eksklusif",
"Aktifkan Optimasi pada Periode Promo"), and the workaround so far has been a
15-second pause for the user to close it by hand plus blind Escapes.

Escape does not close these promo cards either — they have an X that must be
clicked. So each known popup is registered here with a colour signature and a
close target, both measured from a real screencapture.

ADDING A NEW POPUP (one screenshot is enough):
  1. When a run gets stuck, grab the frame: `python3 popups.py --capture`
     (or use the `_dbg_*.png` the bot saves on an anomaly).
  2. Pick 2-3 sample points that are distinctive while the popup is up and
     read as plain page background when it is gone — a saturated brand colour
     is ideal. Note their logical (x, y) and RGB.
  3. Measure the X: find its glyph and take the centre of its bounding box.
     VERIFY IT by drawing a marker at the coordinate and looking at the image —
     text strokes share the X's grey and it is easy to land on a letter instead.
  4. Append an entry below.

All coordinates are LOGICAL (pyautogui) px, converted for pixel reads by
`display`, so entries stay valid across displays of different scale. They are
NOT valid across a different window size — see CLAUDE.md "Coordinates".
"""
import os
import subprocess
import time

import pyautogui

import display

KNOWN_POPUPS = [
    {
        "name": "Rekomendasi Iklan promo card",
        # Top-right floating card: "Tingkatkan penjualan dan performa iklan
        # kamu dengan Halaman Rekomendasi Iklan! Coba sekarang" + "Buka".
        # Seen on Pilih Toko, 2026-09-21. Intermittent — gone minutes later on
        # the same page, which is why it is registered rather than handled ad hoc.
        "template": "popup_rekomendasi_iklan_buka.png",  # the orange "Buka" button
        "search": (1450, 150, 1900, 340),   # left, top, right, bottom to scan
        "threshold": 18.0,                  # max mean abs channel difference
        "close_offset": (37, -55),          # X, relative to the template's top-left
    },
    {
        "name": "Gratis Ongkir XTRA program update",
        # Centred modal on the Iklan page with an orange banner, and NO X — only
        # "Ingatkan Saya Nanti" and "Setuju". It blocked DGLV-M, PLEN.SBY-M and
        # QM-M on 2026-09-24; the generic handler logged "no close X found" and
        # left it, so all three captured the wrong page.
        # The close target is "Ingatkan Saya Nanti". "Setuju" enrols the shop in
        # a paid programme and sits 96px to the right — safe_to_click() refuses
        # the click outright if the target has drifted onto that orange button.
        "template": "popup_gratis_ongkir_xtra.png",   # the orange XTRA banner
        "search": (600, 250, 1350, 700),
        "threshold": 18.0,
        "close_offset": (142, 449),        # "Ingatkan Saya Nanti", from banner top-left
    },
    {
        "name": "Chrome 'Save password?' bubble",
        # Not Shopee's — Chrome's own password-manager bubble, raised when some
        # automated login (pauzi+bar-m@…) filled a form in this Chrome. It hangs
        # under the omnibox over the Pilih Toko Aksi column, hiding the Detail
        # link, so on 2026-12-14 every one of 35 brands read blue=0 and was
        # reported "not found". Escape does not close it (focus is in the page)
        # and neither do page clicks; its X does. X verified with a marker on
        # _dbg_detail_fail_IDL-M.png at (1538, 141).
        "template": "popup_chrome_save_password.png",  # key icon + "Save password?"
        "search": (1000, 200, 1600, 330),
        "threshold": 18.0,
        "close_offset": (398, -109),       # the bubble's X, from template top-left
    },
]

REF_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ref_images")
_templates = {}


def _capture():
    """Grab the current screen as a PIL image (the temp file is not kept)."""
    from PIL import Image
    from config import SCREENSHOT_DIR
    os.makedirs(SCREENSHOT_DIR, exist_ok=True)
    path = os.path.join(SCREENSHOT_DIR, "_tmp_popup_scan.png")
    subprocess.run(["screencapture", "-x", path])
    img = Image.open(path)
    img.load()
    os.remove(path)
    return img


def _template(name):
    from PIL import Image
    if name not in _templates:
        import numpy as np
        img = Image.open(os.path.join(REF_DIR, name)).convert("RGB")
        _templates[name] = np.asarray(img, dtype=np.int16)
    return _templates[name]


def _match(img, spec):
    """Locate a popup by template match. Returns (score, (x, y)) or None.

    Fixed sample points were tried first and failed both ways: the card shifts
    by ~15px between frames (so a known-present popup scored 1/3), and Shopee's
    pages are full of the same orange (so the Iklan page scored 2/3 with no
    popup at all). Matching a distinctive patch inside a search window fixes
    both — it tolerates the shift and is specific enough not to fire on
    unrelated brand colour.

    Coordinates in and out are LOGICAL; the frame is sampled at whatever scale
    the display reports.
    """
    import numpy as np
    tpl = _template(spec["template"])
    th, tw = tpl.shape[:2]

    scale = display.scale()
    frame = np.asarray(img.convert("RGB"), dtype=np.int16)
    if scale != 1.0:
        # Work in logical space so templates stay display-independent.
        from PIL import Image
        lw, lh = round(img.width / scale), round(img.height / scale)
        frame = np.asarray(img.convert("RGB").resize((lw, lh), Image.BILINEAR),
                           dtype=np.int16)

    l, t, r, b = spec["search"]
    l, t = max(0, l), max(0, t)
    r, b = min(frame.shape[1], r), min(frame.shape[0], b)
    if r - l < tw or b - t < th:
        return None

    best = None

    # Coarse pass on a grid, then refine around the winner — a full per-pixel
    # scan of this window is ~76k positions and needlessly slow.
    def scan(y0, y1, x0, x1, step):
        nonlocal best
        for y in range(y0, y1 + 1, step):
            for x in range(x0, x1 + 1, step):
                window = frame[y:y + th, x:x + tw]
                score = float(np.abs(window - tpl).mean())
                if best is None or score < best[0]:
                    best = (score, (x, y))

    scan(t, b - th, l, r - tw, 4)
    if best is None:
        return None
    bx, by = best[1]
    scan(max(t, by - 4), min(b - th, by + 4), max(l, bx - 4), min(r - tw, bx + 4), 1)
    return best


def identify(img=None):
    """Return (spec, score, close_target) for a registered popup on screen, else None."""
    img = _capture() if img is None else img
    for spec in KNOWN_POPUPS:
        found = _match(img, spec)
        if found is None:
            continue
        score, (x, y) = found
        if score <= spec["threshold"]:
            dx, dy = spec["close_offset"]
            return spec, score, (x + dx, y + dy)
    return None


def safe_to_click(img, x, y, radius=22):
    """False if the target sits on (or beside) a Shopee primary-action button.

    Shopee paints affirmative actions — "Setuju", "Aktifkan", "Gabung Sekarang"
    — in brand orange, and they enrol the shop in paid programmes on a client's
    account. Dismissive actions ("Ingatkan Saya Nanti", a plain X) are white or
    outlined grey. So the bot may click a dismissal but must never click orange:
    a close target that has drifted onto one is refused instead.

    Seen 2026-09-24: the "Gratis Ongkir XTRA" modal puts "Ingatkan Saya Nanti"
    and "Setuju" 35px apart. Automating a dismissal there is only acceptable
    with this interlock in front of it.
    """
    for dy in range(-radius // 2, radius // 2 + 1, 3):
        for dx in range(-radius, radius + 1, 3):
            rgb = display.sample(img, x + dx, y + dy)
            if rgb is None:
                continue
            r, g, b = rgb
            if r > 195 and g < 140 and b < 130 and r - g > 65:
                return False
    return True


# --- Generic modal handling -------------------------------------------------
# A registry entry is needed only for popups with no dimmed backdrop (the
# floating promo cards). Proper modals share a structure worth handling once:
# the page behind them is dimmed to a flat grey, the dialog is a bright card,
# and it closes with an X near its top-right corner.
#
# The old is_popup_present() in shopee_ads_screenshot.py looks for r,g,b < 80,
# which is far too strict: the "Optimalkan Iklan" modal (2026-09-21, ALUN-M)
# dimmed the page to 142-153 and was reported as "No popup detected", so every
# card click landed on the dialog and the run produced a screenshot of the
# wrong metrics.

DIM_SAMPLES = [(300, 760), (300, 300), (1750, 760), (1750, 300), (960, 1010)]
DIM_LO, DIM_HI = 60, 215      # a dimmed page, vs ~245-255 undimmed
DIM_NEUTRAL = 14              # r/g/b spread — an overlay greys uniformly


def backdrop_dimmed(img, min_hits=3):
    """True if the page behind looks covered by a modal scrim."""
    hits = 0
    for x, y in DIM_SAMPLES:
        rgb = display.sample(img, x, y)
        if rgb is None:
            continue
        r, g, b = rgb
        if DIM_LO <= max(r, g, b) <= DIM_HI and (max(rgb) - min(rgb)) <= DIM_NEUTRAL:
            hits += 1
    return hits >= min_hits


def modal_box(img):
    """Bounding box of the dialog sitting on the dimmed page.

    Found in two steps, because neither half works alone:

    1. Locate the SCRIM — flat neutral grey, roughly 120..190 on every channel.
       It covers the page but not Chrome's own toolbar.
    2. Inside that region only, take the block that is clearly brighter than it.

    Testing brightness alone picks up the browser toolbar, which is bright and
    sits above the scrim. Testing near-white alone clips the top off any dialog
    with a tinted header — the 2026-10-01 "Bonus Eksklusif" modal has a peach
    gradient at (253,233,223), so the rows holding its close X were dropped from
    the box and the X was reported missing on all 5 brands it blocked.
    """
    import numpy as np
    scale = display.scale()
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    if scale != 1.0:
        from PIL import Image
        a = np.asarray(img.convert("RGB").resize(
            (round(img.width / scale), round(img.height / scale)),
            Image.BILINEAR), dtype=np.int16)

    mx, mn = a.max(axis=2), a.min(axis=2)
    scrim = (mn > 110) & (mx < 195) & ((mx - mn) < 18)
    # Thresholds are a fraction of the frame, not absolute counts: a scrim row
    # spans most of the page (1400-1900px of 1920 in practice), while stray grey
    # in Chrome's own toolbar never does. An absolute 200 let the toolbar in and
    # put the box top at y=90 instead of the page top at y=151.
    h, w = scrim.shape
    scrim_rows = np.where(scrim.sum(axis=1) > 0.45 * w)[0]
    scrim_cols = np.where(scrim.sum(axis=0) > 0.25 * h)[0]
    if scrim_rows.size == 0 or scrim_cols.size == 0:
        return None
    t0, b0 = int(scrim_rows[0]), int(scrim_rows[-1])
    l0, r0 = int(scrim_cols[0]), int(scrim_cols[-1])

    region = a[t0:b0 + 1, l0:r0 + 1]
    bright = (region.max(axis=2) > 200)
    rows = np.where(bright.sum(axis=1) > 150)[0]
    cols = np.where(bright.sum(axis=0) > 60)[0]
    if rows.size == 0 or cols.size == 0:
        return None
    box = (l0 + int(cols[0]), t0 + int(rows[0]),
           l0 + int(cols[-1]), t0 + int(rows[-1]))

    # Sanity-check the shape before anyone clicks inside it. macOS notification
    # banners sit on top of the scrim at the right edge of the screen and are
    # bright, so they merge into the box and drag it across most of the frame —
    # on 2026-09-28 that produced a "close X" sitting on a Notification Centre
    # banner ("Data Isn't Syncing"), which a click would have actioned. A real
    # dialog is a block in the middle, not something hugging an edge.
    bw, bh = box[2] - box[0], box[3] - box[1]
    frame_w, frame_h = a.shape[1], a.shape[0]
    if bw > 0.60 * frame_w or bw < 150 or bh < 80:
        return None
    if box[2] > frame_w - 30 or box[0] < 30:
        return None
    return box


def find_close_x(img, box, margin=90):
    """Centre of the X glyph in the dialog's top-right corner, or None.

    Constrained to that corner of a confirmed modal, so it cannot wander off and
    click something else — the failure mode that makes a free-roaming glyph hunt
    too risky on its own.

    Candidate pixels are CLUSTERED before being judged. Taking the bounding box
    of every grey pixel in the corner does not work: on the 2026-09-21 "Optimalkan
    Iklan" modal a single stray pixel on the dialog's rounded corner stretched the
    box from the glyph's true 12x12 to 41x42, and the shape test threw the real X
    away.
    """
    l, t, r, b = box
    pts = set()
    for y in range(t, min(t + margin, b)):
        for x in range(max(l, r - margin), r):
            rgb = display.sample(img, x, y)
            if rgb is None:
                continue
            cr, cg, cb = rgb
            # Close glyphs range from mid grey to very light: the 2026-10-01
            # "Bonus Eksklusif" X reads ~142, the "Update titik lokasi" X on the
            # same day ~211-244. An upper bound of 205 found the first and
            # missed the second. White (>=250) is still excluded, and the
            # shape/size test below is what actually rejects stray text.
            if 90 < cr < 246 and abs(cr - cg) < 18 and abs(cg - cb) < 18:
                pts.add((x, y))

    best = None
    while pts:
        stack = [next(iter(pts))]
        comp = []
        while stack:
            q = stack.pop()
            if q in pts:
                pts.discard(q)
                comp.append(q)
                for dx in (-2, -1, 0, 1, 2):
                    for dy in (-2, -1, 0, 1, 2):
                        n = (q[0] + dx, q[1] + dy)
                        if n in pts:
                            stack.append(n)
        xs = [q[0] for q in comp]
        ys = [q[1] for q in comp]
        w, h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        # An X is small, roughly square, and a solid little cluster of strokes.
        if 8 <= w <= 40 and 8 <= h <= 40 and 0.6 < w / h < 1.7 and len(comp) >= 12:
            if best is None or len(comp) > best[0]:
                best = (len(comp), ((min(xs) + max(xs)) // 2,
                                    (min(ys) + max(ys)) // 2))
    return best[1] if best else None


def dismiss_modal(verbose=True, rounds=4):
    """Close dimmed-backdrop modals by their X, peeling stacked ones.

    Shopee stacks them: on 2026-10-08 ELF-M had a promo dialog over a "Misi
    Hadiah Eksklusif" dialog, so closing the first left the backdrop dimmed and
    the cards still covered. A single pass reported "backdrop still dimmed" and
    gave up, and the brand captured the wrong metrics. Each round must close a
    DIFFERENT box, otherwise the same dialog is refusing to go and looping would
    just click it forever.
    """
    closed = 0
    seen = set()
    for _ in range(rounds):
        if not _dismiss_one_modal(verbose, seen):
            break
        closed += 1
    return closed > 0


def _dismiss_one_modal(verbose, seen):
    img = _capture()
    if not backdrop_dimmed(img):
        return False
    box = modal_box(img)
    if box is None:
        if verbose:
            print("    Dimmed backdrop but no dialog box found")
        return False
    if box in seen:
        if verbose:
            print(f"    Dialog at {box} did not close — not clicking it again")
        return False
    seen.add(box)
    target = find_close_x(img, box)
    if target is None:
        if verbose:
            print(f"    Modal at {box} but no close X found — leaving it")
        return False
    if not safe_to_click(img, *target):
        if verbose:
            print(f"    ⚠ Modal at {box}: close target {target} sits on an "
                  f"orange (affirmative) button — REFUSING to click it")
        return False
    if verbose:
        print(f"    Modal at {box}, clicking its X at {target}")
    pyautogui.click(*target)
    time.sleep(1.5)
    if backdrop_dimmed(_capture()):
        # Not necessarily a failure: another dialog may be stacked underneath.
        # The caller loops, and the `seen` set stops it clicking the same box.
        if verbose:
            print("    Backdrop still dimmed — checking for another dialog "
                  "underneath")
        return True
    if verbose:
        print("    Modal closed")
    return True


def dismiss(rounds=3, verbose=True):
    """Close every registered popup currently on screen.

    Returns the list of popup names actually dismissed. Each close is verified
    by re-checking the signature, so a stale coordinate reports a failure
    instead of silently doing nothing.
    """
    closed = []
    for _ in range(rounds):
        found = identify()
        if not found:
            break
        spec, score, target = found
        if not safe_to_click(_capture(), *target):
            if verbose:
                print(f"    ⚠ {spec['name']}: close target {target} sits on an "
                      f"orange (affirmative) button — REFUSING to click it")
            break
        if verbose:
            print(f"    Known popup: {spec['name']} (match {score:.1f}), "
                  f"clicking close at {target}")
        pyautogui.click(*target)
        time.sleep(1.2)
        still = identify()
        if still and still[0]["name"] == spec["name"]:
            if verbose:
                print(f"    ⚠ {spec['name']} still on screen after clicking "
                      f"{target} — the close offset may be stale. Re-measure "
                      f"with: python3 popups.py --capture")
            break
        closed.append(spec["name"])
        if verbose:
            print(f"    Closed: {spec['name']}")
    return closed


def save_study_shot(tag="popup"):
    """Save a full screencapture for working out a new popup's signature."""
    return display.save_debug_shot(f"popup_study_{tag}")


if __name__ == "__main__":
    import sys
    if "--capture" in sys.argv:
        save_study_shot()
    elif "--dismiss" in sys.argv:
        print("Dismissed:", dismiss() or "nothing")
    else:
        found = identify()
        if found:
            spec, score, target = found
            print(f"Popup on screen: {spec['name']} "
                  f"(match {score:.1f} <= {spec['threshold']}), "
                  f"close target {target}")
        else:
            print("No registered popup detected.")
            print(f"Registry holds {len(KNOWN_POPUPS)}: "
                  + ", ".join(p["name"] for p in KNOWN_POPUPS))
