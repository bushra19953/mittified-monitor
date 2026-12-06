"""Screenshot every app tab on real data_live content (read-only).

Run under xvfb-run: switches the Notebook through Morning Queue +
all six detail tabs, captures the window with mss, saves one PNG per
tab into verification/ui_screenshots/. Never clicks a decision button
and never writes to data_live.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "slices"))

import tkinter as tk

from mittified_monitor.ui.shell import DETAIL_TABS, TriageApp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(ROOT, "data_live")
OUT = os.path.join(ROOT, "verification", "ui_screenshots")
TABS = ["Morning Queue"] + list(DETAIL_TABS)
FILES = {
    "Morning Queue": "queue.png",
    "Surfaces": "surfaces.png",
    "Leads": "leads.png",
    "Creators": "creators.png",
    "Comments": "comments.png",
    "Trends": "trends.png",
    "Learning": "learning.png",
}


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    import mss

    root = tk.Tk()
    app = TriageApp(root, base=BASE)
    idx = 0

    def step():
        nonlocal idx
        if idx >= len(TABS):
            app.close()
            root.destroy()
            return
        name = TABS[idx]
        idx += 1
        app.notebook.select(app.tabs[name])
        root.update_idletasks()
        root.update()
        x, y = root.winfo_rootx(), root.winfo_rooty()
        w, h = root.winfo_width(), root.winfo_height()
        with mss.mss() as shot:
            img = shot.grab({"left": x, "top": y, "width": w, "height": h})
            mss.tools.to_png(img.rgb, img.size, output=os.path.join(OUT, FILES[name]))
        print(f"{name}: {w}x{h} -> {FILES[name]}")
        root.after(300, step)

    root.after(500, step)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
