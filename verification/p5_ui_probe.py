"""UI probe: drive the real TriageApp under Xvfb, dump widget state,
click Cover, confirm on-disk autosave. Fixtures only.
Usage: xvfb-run -a <venv>/bin/python /tmp/p5_ui_probe.py
"""
import json, os, sys, tempfile
from datetime import datetime, timedelta, timezone

ROOT = os.path.expanduser("~/workspace/mittified_monitor")
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "slices"))

from mittified_monitor.core.models import AssetPacket, Lead, to_dict
from mittified_monitor.core.store import JsonlStore

NOW = datetime(2026, 12, 6, 7, 0, tzinfo=timezone.utc)
def ts(dt): return dt.isoformat(timespec="seconds")
tmp = tempfile.mkdtemp(prefix="p5ui_")
print("DATA DIR:", tmp)

# one flash lead (3.5x youtube + 4x x) + 2 normal leads + packets + cached PNG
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
    Lead(lead_id="U2", title="creator_beta responds",
         entities=["creator_beta"], platforms=["x"],
         earliest_receipt_at=ts(NOW - timedelta(hours=1)),
         earliest_receipt_url="https://example.invalid/u2", score=60,
         signal_to_noise=1.5, temperature="rivalry", status="new", created_at=ts(NOW - timedelta(hours=1))),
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
p.append(to_dict(AssetPacket("up3", "https://example.invalid/up3", ts(NOW - timedelta(days=1)),
                             "creator_alpha", "youtube", "post",
                             text="creator_alpha earlier post about creator_beta")))
# cached still: 320x180 solid PNG via Pillow if present, else 1x1
preview_dir = os.path.join(tmp, "previews")
os.makedirs(preview_dir)
png = os.path.join(preview_dir, "U0.png")
try:
    from PIL import Image
    Image.new("RGB", (320, 180), (30, 90, 160)).save(png)
    print("preview PNG: 320x180 via Pillow")
except Exception:
    import zlib, struct
    def _png(w, h, rgb):
        def _chunk(t, d):
            c = t + d
            return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
        raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
        return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b""))
    open(png, "wb").write(_png(320, 180, (30, 90, 160)))
    print("preview PNG: 320x180 valid")

import tkinter as tk
from mittified_monitor.ui.shell import TriageApp, run

root = tk.Tk()
app = TriageApp(root, base=tmp, now=NOW)
root.update_idletasks()
root.update()

def dump(label):
    print(f"--- {label} ---")
    print("queue list:", list(app.queue_list.get(0, "end")))
    print("flash label:", app.flash_label.cget("text"))
    print("title:", app.title_label.cget("text"))
    print("verdict:", app.verdict_label.cget("text"))
    for i, lab in enumerate(app.line_labels):
        print(f"line{i+1} ({len(lab.cget('text'))}ch):", lab.cget("text"))
    print("preview label:", app.preview_label.cget("text"))
    print("preview image set:", bool(str(app.preview_label.cget("image"))))
    print("play button state:", app.play_button.cget("state"))
    print("preview text:", app.preview_text.get("1.0", "end").strip()[:200])
    print("detail text:\n", app.detail_text.get("1.0", "end").strip())
    print("progress:", app.progress_label.cget("text"))

dump("FIRST RENDER (expect FLASH U0 first)")
# screenshot hook: save window geometry for the outer screenshot script
print("GEOMETRY:", root.winfo_geometry())
# click Cover on the flash lead
first = app.current_lead.lead_id if app.current_lead else None
app.do_decision("cover")
root.update_idletasks()
print("clicked cover on:", first)
print("state file:", open(os.path.join(tmp, "triage_state.json")).read())
print("decisions.jsonl:", open(os.path.join(tmp, "decisions.jsonl")).read().strip())
dump("AFTER COVER (expect U0 gone, next lead shown)")
# keyboard shortcut: press 'w' on current lead via event
root.event_generate("w")
root.update_idletasks()
print("after 'w' keypress, state:", open(os.path.join(tmp, "triage_state.json")).read())
# screenshot the window if mss is available
try:
    import mss
    root.update()
    with mss.mss() as shot:
        mon = {"left": root.winfo_rootx(), "top": root.winfo_rooty(),
               "width": root.winfo_width(), "height": root.winfo_height()}
        shot.shot(mon=mon, output="/tmp/p5_ui.png")
    print("screenshot saved: /tmp/p5_ui.png", mon)
except Exception as e:
    print("screenshot skipped:", e)
root.destroy()
print("UI PROBE DONE")
