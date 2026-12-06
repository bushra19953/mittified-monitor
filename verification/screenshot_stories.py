"""Screenshot the Surfaces tab on the scratch pipeline store, where the
one proven TikTok story packet lives (data_live roster has no active
story). Read-only; never writes to the store."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "slices"))

import tkinter as tk

from mittified_monitor.ui.shell import TriageApp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(ROOT, "scratch_pipeline_stories")
OUT = os.path.join(ROOT, "verification", "ui_screenshots_stories")
TABS = ["Surfaces", "Comments"]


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
            mss.tools.to_png(img.rgb, img.size,
                             output=os.path.join(OUT, f"{name.lower()}.png"))
        print(f"{name}: {w}x{h} -> {name.lower()}.png")
        root.after(300, step)

    root.after(500, step)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
