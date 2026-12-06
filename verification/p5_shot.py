"""Screenshot probe: launch the real app window under Xvfb, screenshot it.
Run: xvfb-run -a /tmp/shotvenv/bin/python /tmp/p5_shot.py
Reuses the p5_ui_probe fixture builder by importing it is messy; rebuild a
small fixture dir here (fixtures only).
"""
import os, sys, tempfile, time
from datetime import datetime, timedelta, timezone

ROOT = os.path.expanduser("~/workspace/mittified_monitor")
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "slices"))
sys.path.insert(0, "/tmp/shotvenv/lib/python3.12/site-packages")

from mittified_monitor.core.models import AssetPacket, Lead, to_dict
from mittified_monitor.core.store import JsonlStore

NOW = datetime(2026, 12, 6, 7, 0, tzinfo=timezone.utc)
def ts(dt): return dt.isoformat(timespec="seconds")
tmp = tempfile.mkdtemp(prefix="p5shot_")
leads = [
    Lead(lead_id="U0", title="Feud erupts: creator_alpha calls out creator_beta",
         entities=["creator_alpha", "creator_beta"], platforms=["youtube", "x"],
         earliest_receipt_at=ts(NOW - timedelta(hours=2)),
         earliest_receipt_url="https://example.invalid/u0", score=92,
         signal_to_noise=3.0, temperature="outrage", status="new", created_at=ts(NOW - timedelta(hours=2))),
    Lead(lead_id="U1", title="creator_alpha teases new series",
         entities=["creator_alpha"], platforms=["youtube"],
         earliest_receipt_at=ts(NOW - timedelta(hours=3)),
         earliest_receipt_url="https://example.invalid/u1", score=70,
         signal_to_noise=2.0, temperature="curiosity", status="new", created_at=ts(NOW - timedelta(hours=3))),
]
s = JsonlStore("leads", base=tmp)
for l in leads: s.append(to_dict(l))
v = JsonlStore("velocity", base=tmp)
for surf, ratio in (("youtube", 3.5), ("x", 4.0)):
    v.append({"lead_id": "U0", "surface": surf, "views_per_hour": ratio * 1000,
              "baseline_rate": 1000, "window_minutes": 60,
              "measured_at": ts(NOW - timedelta(minutes=30))})
p = JsonlStore("packets", base=tmp)
p.append(to_dict(AssetPacket("up1", "https://example.invalid/up1", ts(NOW - timedelta(hours=2)),
                             "creator_alpha", "youtube", "clip",
                             text="creator_alpha calls out creator_beta in a new video")))
p.append(to_dict(AssetPacket("up2", "https://example.invalid/up2", ts(NOW - timedelta(minutes=50)),
                             "creator_beta", "x", "comment_thread",
                             text="you are lying, show proof", metrics={"heat": 55.0})))
from PIL import Image
os.makedirs(os.path.join(tmp, "previews"))
Image.new("RGB", (320, 180), (30, 90, 160)).save(os.path.join(tmp, "previews", "U0.png"))

import tkinter as tk
from mittified_monitor.ui.shell import TriageApp
root = tk.Tk()
app = TriageApp(root, base=tmp, now=NOW)
root.update_idletasks(); root.update()
time.sleep(0.5)
root.update()
import mss
import mss.tools
with mss.mss() as shot:
    mon = {"left": root.winfo_rootx(), "top": root.winfo_rooty(),
           "width": root.winfo_width(), "height": root.winfo_height()}
    img = shot.grab(mon)
    mss.tools.to_png(img.rgb, img.size, output="/tmp/p5_ui.png")
print("saved /tmp/p5_ui.png", mon)
from PIL import Image as I
im = I.open("/tmp/p5_ui.png")
print("size:", im.size, "mode:", im.mode)
colors = im.getcolors(maxcolors=1000000)
print("distinct colors:", len(colors) if colors else ">1M")
root.destroy()
