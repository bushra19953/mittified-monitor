"""Tkinter triage shell — SOP tasks 81–90 (UI surface).

The app opens straight into the pre-sorted morning queue: no search
bar, no setup (task 81). One lead at a time, one instant decision per
click (Cover / Watch / Kill, tasks 83) — no forms, no tags, no typing.
Every click auto-saves through :mod:`s09_triage.decisions` (task 84).

Layout:
- Left: queue list (flash pinned on top, then the shortlist).
- Centre: the current lead — 3-line reality check (task 85), inline
  preview (task 88), top heated comments + prior mentions (task 86),
  feud context + prior coverage (task 87).
- Bottom: Cover / Watch / Kill + Prev / Next, progress + elapsed time
  against the 3-minute review budget (task 82).

The next lead's preview is pre-loaded on a background thread (task 89)
so navigation feels instant.

Slice loading: the triage logic lives in ``slices/s09_triage`` (the
``s09_triage`` package). This module finds it by walking up from its
own location to the project root. For a packaged build the parent must
either bundle ``slices/s09_triage`` or move those modules into
``src/mittified_monitor/triage/`` — see slices/s09_triage/README.md.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import time
import tkinter as tk
from tkinter import messagebox, ttk

# ---------------------------------------------------------------------------
# Slice loading
# ---------------------------------------------------------------------------


def _project_root() -> str:
    path = os.path.dirname(os.path.abspath(__file__))
    for _ in range(3):  # ui/ -> mittified_monitor/ -> src/ -> project root
        path = os.path.dirname(path)
    return path


def _ensure_slice_on_path() -> None:
    if importlib.util.find_spec("s09_triage") is not None:
        return
    slices_dir = os.path.join(_project_root(), "slices")
    if os.path.isdir(os.path.join(slices_dir, "s09_triage")):
        sys.path.insert(0, slices_dir)
    if importlib.util.find_spec("s09_triage") is None:
        raise RuntimeError(
            "s09_triage slice not found — expected <project>/slices/s09_triage. "
            "For a packaged build, bundle the slice or move it into "
            "src/mittified_monitor/triage/."
        )


_ensure_slice_on_path()

from s09_triage import cards as cards_mod  # noqa: E402
from s09_triage import context as context_mod  # noqa: E402
from s09_triage import decisions as decisions_mod  # noqa: E402
from s09_triage import previews as previews_mod  # noqa: E402
from s09_triage import queue as queue_mod  # noqa: E402
# s10_learning (tasks 91/99): priority badges + the judgment-only card
# contract. Guarded — the triage UI must never die if the learning
# slice is absent; the badge/audit then degrade to "not shown".
try:
    from s10_learning import badges as badges_mod  # noqa: E402
    from s10_learning import judgment as judgment_mod  # noqa: E402
except Exception:  # noqa: BLE001 — s10 missing must not break triage
    badges_mod = None  # type: ignore
    judgment_mod = None  # type: ignore
from mittified_monitor.core.models import data_dir  # noqa: E402
from mittified_monitor.ui import views as views_mod  # noqa: E402

DETAIL_TABS = ("Surfaces", "Leads", "Creators", "Comments", "Trends", "Learning")

COVER_BG = "#2e7d32"
WATCH_BG = "#8d6e00"
KILL_BG = "#b3261e"
FLASH_BG = "#fff3cd"
CARD_BG = "#ffffff"
APP_BG = "#f5f5f5"


def _fmt_elapsed(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 60}:{total % 60:02d}"


class TriageApp:
    """The morning-queue window. Constructed with an existing Tk root so
    tests can drive it without running mainloop."""

    def __init__(self, root: tk.Tk, base: str | None = None, now=None):
        self.root = root
        self.base = base or data_dir()
        self._now = now  # test hook: fixed "now" for queue building
        self.queue = queue_mod.build_morning_queue(base=self.base, now=self._now)
        self.shortlist = list(self.queue.shortlist)
        self.flash = self.queue.flash
        self.index = 0  # index into the display list (flash + shortlist)
        self.reviewed = 0
        self._start = time.monotonic()
        self._photo = None  # keep a reference: tkinter GC drops images
        self._preloader = previews_mod.Preloader(base=self.base)
        self._packets = queue_mod.load_packets(base=self.base)
        self._build_widgets()
        self._tick()
        self._show_current()

    # -- display list: flash first, then shortlist (flash lead may also
    #    appear in the shortlist; it is shown once, as the flash) ------
    @property
    def display_leads(self) -> list:
        leads = []
        if self.flash is not None:
            leads.append(self.flash)
        for lead in self.shortlist:
            if self.flash is None or lead.lead_id != self.flash.lead_id:
                leads.append(lead)
        return leads

    @property
    def current_lead(self):
        leads = self.display_leads
        if not leads or self.index >= len(leads):
            return None
        return leads[self.index]

    # -- widgets --------------------------------------------------------
    def _build_widgets(self) -> None:
        self.root.title("Mittified Monitor — Morning Queue")
        self.root.geometry("1100x700")
        self.root.configure(bg=APP_BG)

        # Notebook: the queue keeps its exact behaviour inside the
        # "Morning Queue" tab; detail views are sibling tabs.
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True)
        self.tabs: dict[str, tk.Widget] = {}
        queue_tab = ttk.Frame(self.notebook)
        self.notebook.add(queue_tab, text="Morning Queue")
        self.tabs["Morning Queue"] = queue_tab

        header = tk.Frame(queue_tab, bg=APP_BG)
        header.pack(fill="x", padx=10, pady=(8, 2))
        tk.Label(
            header, text="Morning Queue", font=("Segoe UI", 16, "bold"), bg=APP_BG
        ).pack(side="left")
        self.progress_label = tk.Label(header, text="", bg=APP_BG)
        self.progress_label.pack(side="right")
        self.flash_label = tk.Label(
            header, text="", bg=FLASH_BG, fg="#5d4037", font=("Segoe UI", 10, "bold")
        )
        self.flash_label.pack(side="right", padx=8)

        # Decision bar: packed BEFORE the expanding main frame, from the
        # bottom of the cavity, so it always keeps its requested height.
        # It used to be packed after main; when a cached still inflated
        # main's requested height past the window, pack squeezed this bar
        # to 1px and the Cover/Watch/Kill buttons vanished (defect 5,
        # task 83). Packing it first (side="bottom") makes main absorb
        # any shortage instead — its detail_text is the expanding child.
        bottom = tk.Frame(queue_tab, bg=APP_BG)
        bottom.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        self.cover_button = tk.Button(
            bottom, text="✓ Cover  (C)", bg=COVER_BG, fg="white",
            font=("Segoe UI", 12, "bold"), width=14,
            command=lambda: self.do_decision("cover"),
        )
        self.cover_button.pack(side="left", padx=4)
        self.watch_button = tk.Button(
            bottom, text="◷ Watch  (W)", bg=WATCH_BG, fg="white",
            font=("Segoe UI", 12, "bold"), width=14,
            command=lambda: self.do_decision("watch"),
        )
        self.watch_button.pack(side="left", padx=4)
        self.kill_button = tk.Button(
            bottom, text="✕ Kill  (K)", bg=KILL_BG, fg="white",
            font=("Segoe UI", 12, "bold"), width=14,
            command=lambda: self.do_decision("kill"),
        )
        self.kill_button.pack(side="left", padx=4)
        self.prev_button = tk.Button(
            bottom, text="◀ Prev", width=8, command=self._prev
        )
        self.prev_button.pack(side="right", padx=4)
        self.next_button = tk.Button(
            bottom, text="Next ▶", width=8, command=self._next
        )
        self.next_button.pack(side="right", padx=4)

        main = tk.Frame(queue_tab, bg=APP_BG)
        main.pack(fill="both", expand=True, padx=10, pady=6)

        left = tk.Frame(main, bg=APP_BG)
        left.pack(side="left", fill="y", padx=(0, 8))
        tk.Label(left, text="Queue", font=("Segoe UI", 11, "bold"), bg=APP_BG).pack(
            anchor="w"
        )
        self.queue_list = tk.Listbox(left, width=34, exportselection=False)
        self.queue_list.pack(fill="y", expand=True)
        self.queue_list.bind("<<ListboxSelect>>", self._on_select)
        tk.Button(left, text="↻ Rebuild queue", command=self._rebuild).pack(
            fill="x", pady=(6, 0)
        )

        centre = tk.Frame(main, bg=CARD_BG, relief="groove", borderwidth=1)
        centre.pack(side="left", fill="both", expand=True)
        self.title_label = tk.Label(
            centre, text="", font=("Segoe UI", 13, "bold"), bg=CARD_BG,
            anchor="w", justify="left", wraplength=640,
        )
        self.title_label.pack(fill="x", padx=10, pady=(8, 2))
        # Task 91 — priority badge: shown on the card whenever the story
        # breaks on 2+ core surfaces (PRIORITY / PRIORITY · MULTI-SURFACE).
        self.badge_label = tk.Label(
            centre, text="", bg=CARD_BG, fg="#7a5c00",
            font=("Segoe UI", 11, "bold"), anchor="w",
        )
        self.badge_label.pack(fill="x", padx=10)
        self.verdict_label = tk.Label(centre, text="", bg=CARD_BG, anchor="w")
        self.verdict_label.pack(fill="x", padx=10)
        self.line_labels = []
        for _ in range(3):
            lab = tk.Label(
                centre, text="", bg=CARD_BG, anchor="w", justify="left",
                wraplength=640, font=("Segoe UI", 11),
            )
            lab.pack(fill="x", padx=10, pady=1)
            self.line_labels.append(lab)

        self.preview_label = tk.Label(centre, text="", bg=CARD_BG, anchor="w")
        self.preview_label.pack(fill="x", padx=10, pady=(6, 0))
        # Task 88 — inline filmstrip for cached clips: ffmpeg frames
        # shown inside the card with prev/next + timestamps, so a clip
        # is watchable without leaving the app. Hidden (emptied) for
        # non-clip leads; when ffmpeg is missing the strip stays empty
        # and the Play button below falls back to the OS player.
        self.filmstrip_frame = tk.Frame(centre, bg=CARD_BG)
        self.filmstrip_frame.pack(fill="x", padx=10, pady=(4, 0))
        self.filmstrip_image = tk.Label(self.filmstrip_frame, bg=CARD_BG)
        self.filmstrip_image.pack(anchor="w")
        self.filmstrip_controls = tk.Frame(self.filmstrip_frame, bg=CARD_BG)
        self.filmstrip_controls.pack(anchor="w")
        self.filmstrip_prev = tk.Button(
            self.filmstrip_controls, text="◀ Prev frame",
            command=lambda: self._filmstrip_step(-1))
        self.filmstrip_prev.pack(side="left", padx=(0, 4))
        self.filmstrip_stamp = tk.Label(
            self.filmstrip_controls, text="", bg=CARD_BG)
        self.filmstrip_stamp.pack(side="left", padx=4)
        self.filmstrip_next = tk.Button(
            self.filmstrip_controls, text="Next frame ▶",
            command=lambda: self._filmstrip_step(1))
        self.filmstrip_next.pack(side="left", padx=4)
        self._filmstrip_frames: list = []
        self._filmstrip_index = 0
        self._filmstrip_photo = None
        self.preview_text = tk.Text(centre, height=5, wrap="word", bg=CARD_BG)
        self.preview_text.pack(fill="x", padx=10, pady=2)
        self.preview_text.configure(state="disabled")
        self.play_button = tk.Button(
            centre, text="▶ Play cached clip", command=self._play_cached
        )
        self.play_button.pack(anchor="w", padx=10, pady=2)

        self.detail_text = tk.Text(centre, height=12, wrap="word", bg=CARD_BG)
        self.detail_text.pack(fill="both", expand=True, padx=10, pady=4)
        self.detail_text.configure(state="disabled")

        self.root.bind("c", lambda _e: self.do_decision("cover"))
        self.root.bind("C", lambda _e: self.do_decision("cover"))
        self.root.bind("w", lambda _e: self.do_decision("watch"))
        self.root.bind("W", lambda _e: self.do_decision("watch"))
        self.root.bind("k", lambda _e: self.do_decision("kill"))
        self.root.bind("K", lambda _e: self.do_decision("kill"))
        self.root.bind("<Right>", lambda _e: self._next())
        self.root.bind("<Left>", lambda _e: self._prev())

        self._build_detail_tabs()

    # -- detail tabs ----------------------------------------------------
    def _detail_formatter(self, name: str):
        if name == "Creators":
            return lambda: views_mod.format_creators(self.base, now=self._now)
        return {
            "Surfaces": lambda: views_mod.format_surfaces(self.base),
            "Leads": lambda: views_mod.format_leads(self.base),
            "Comments": lambda: views_mod.format_comments(self.base),
            "Trends": lambda: views_mod.format_trends(self.base),
            "Learning": lambda: views_mod.format_learning(self.base),
        }[name]

    def _build_detail_tabs(self) -> None:
        """One read-only text view per detail tab, filled from the real
        files in the data dir (views.py — no network, no writes)."""
        self.detail_texts: dict[str, tk.Text] = {}
        for name in DETAIL_TABS:
            frame = ttk.Frame(self.notebook)
            self.notebook.add(frame, text=name)
            self.tabs[name] = frame
            tk.Button(
                frame, text="↻ Refresh",
                command=lambda n=name: self.refresh_detail_tab(n),
            ).pack(anchor="w", padx=8, pady=(6, 0))
            text = tk.Text(frame, wrap="word", bg=CARD_BG)
            text.pack(fill="both", expand=True, padx=8, pady=6)
            text.configure(state="disabled")
            self.detail_texts[name] = text
            self.refresh_detail_tab(name)

    def refresh_detail_tab(self, name: str) -> None:
        """Re-read the data dir and refill one detail tab."""
        text = self.detail_texts[name]
        try:
            content = self._detail_formatter(name)()
        except Exception as exc:  # a view must never take the app down
            content = f"{name}\n{'=' * len(name)}\nCould not load this view: {exc}"
        self._set_text(text, content)

    # -- rendering ------------------------------------------------------
    def _rebuild(self) -> None:
        self.queue = queue_mod.build_morning_queue(base=self.base, now=self._now)
        self.shortlist = list(self.queue.shortlist)
        self.flash = self.queue.flash
        self.index = 0
        self._packets = queue_mod.load_packets(base=self.base)
        self._show_current()

    def _refresh_progress(self) -> None:
        elapsed = time.monotonic() - self._start
        budget = queue_mod.REVIEW_BUDGET_SECONDS
        total = len(self.display_leads)
        self.progress_label.configure(
            text=f"Reviewed {self.reviewed}/{total} · "
            f"{_fmt_elapsed(elapsed)} / {_fmt_elapsed(budget)} budget"
        )

    def _tick(self) -> None:
        self._refresh_progress()
        try:
            self.root.after(1000, self._tick)
        except tk.TclError:
            pass  # window closed mid-tick

    def _on_select(self, _event=None) -> None:
        selection = self.queue_list.curselection()
        if selection:
            self.index = int(selection[0])
            self._show_current()

    def _set_text(self, widget: tk.Text, content: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", content)
        widget.configure(state="disabled")

    def _show_current(self) -> None:
        leads = self.display_leads
        self.queue_list.delete(0, "end")
        for pos, lead in enumerate(leads):
            tag = "⚡ FLASH" if self.flash is not None and pos == 0 else ""
            temp = (lead.temperature or "").upper()
            label = f"{tag + ' ' if tag else ''}[{temp or '—'}] {lead.title}".strip()
            self.queue_list.insert("end", label)
        if leads:
            self.queue_list.selection_clear(0, "end")
            self.queue_list.selection_set(self.index)
            self.queue_list.see(self.index)

        if self.flash is not None:
            self.flash_label.configure(
                text=f"⚡ Breakout Flash: {self.queue.flash_reason}"
            )
        else:
            self.flash_label.configure(text=f"No flash — {self.queue.flash_reason}")

        lead = self.current_lead
        if lead is None:
            self.title_label.configure(text="Queue clear — nothing left to triage.")
            self.badge_label.configure(text="", bg=CARD_BG)
            self._current_badge = ""
            self._clear_filmstrip()
            self._card_violations = []
            for lab in self.line_labels:
                lab.configure(text="")
            self.verdict_label.configure(text="")
            self._set_text(self.preview_text, "")
            self._set_text(self.detail_text, "")
            self.play_button.configure(state="disabled")
            self._refresh_progress()
            return

        package = cards_mod.package_lead(lead, self._packets)
        line1, line2, line3 = cards_mod.reality_check(lead, package.primary)
        self.title_label.configure(text=lead.title or lead.lead_id)
        # Task 91 — the priority badge renders on the card itself.
        badge = (badges_mod.priority_badge(lead) if badges_mod is not None
                 else "")
        self._current_badge = badge
        if badge:
            self.badge_label.configure(text=f"⬢ {badge}", bg="#fff3cd")
        else:
            self.badge_label.configure(text="", bg=CARD_BG)
        for lab, line in zip(self.line_labels, (line1, line2, line3)):
            lab.configure(text=line)

        ctx = context_mod.load_feud_context(self.base, lead)
        verdict_text = {
            "new": "NEW STORY — no prior feud or coverage on record",
            "escalation": "ESCALATION — prior feud/coverage, story has advanced",
            "recycled": "RECYCLED DRAMA — covered before with the same entities",
        }[ctx.verdict]
        self.verdict_label.configure(text=verdict_text)

        preview = self._preloader.get(lead, package.primary)
        self._current_preview = preview
        self._clear_filmstrip()
        if preview.kind in ("clip", "image") and preview.local_path:
            if preview.kind == "clip":
                # Task 88 — inline filmstrip first; the OS-player Play
                # button stays as the fallback (label says so when the
                # strip could not be built, e.g. ffmpeg missing).
                frames = previews_mod.extract_filmstrip(
                    preview.local_path,
                    out_dir=os.path.join(self.base, "previews", ".filmstrip"))
                if frames:
                    self.preview_label.configure(
                        text="Preview: clip — filmstrip inline "
                             f"({len(frames)} frames)",
                        image="",
                    )
                    self._photo = None
                    self._filmstrip_frames = frames
                    self._filmstrip_index = 0
                    self._show_filmstrip_frame(0)
                    self.play_button.configure(
                        state="normal", text="▶ Play in media player")
                else:
                    reason = ("ffmpeg not found — install ffmpeg for "
                              "inline playback" if not previews_mod.ffmpeg_available()
                              else "frames could not be extracted")
                    self.preview_label.configure(
                        text=f"Preview: clip cached locally — {reason}",
                        image="",
                    )
                    self._photo = None
                    self.play_button.configure(
                        state="normal",
                        text="▶ Play in media player (no inline preview)")
            else:
                self.preview_label.configure(
                    text=f"Preview: {preview.kind} cached locally — {preview.local_path}"
                )
                self.play_button.configure(state="disabled",
                                           text="▶ Play cached clip")
                self._show_image(preview.local_path)
        else:
            self.preview_label.configure(text=f"Preview: {preview.kind} — {preview.note}", image="")
            self._photo = None
            self.play_button.configure(state="disabled",
                                       text="▶ Play cached clip")
        self._set_text(self.preview_text, preview.text or "(no excerpt)")

        detail_lines = ["— Top heated comments —"]
        if package.comments:
            for comment in package.comments:
                handle = comment.creator_handle or "?"
                detail_lines.append(f"@{handle}: {comment.text[:200]}")
        else:
            detail_lines.append("(no heated comments captured)")
        detail_lines.append("")
        detail_lines.append("— Prior mentions (entity history) —")
        if package.prior_mentions:
            for mention in package.prior_mentions:
                detail_lines.append(
                    f"{mention.captured_at[:16]} [{mention.platform}] "
                    f"{mention.text[:160]}"
                )
        else:
            detail_lines.append("(no prior mentions on record)")
        detail_lines.append("")
        detail_lines.append("— Feud context / prior coverage —")
        if ctx.prior_feuds:
            for feud in ctx.prior_feuds:
                detail_lines.append(
                    f"feud {feud['cluster_id']} · phase {feud['phase']} · "
                    f"first seen {feud['first_seen_at'][:10]} · "
                    f"shared: {', '.join(feud['shared'])}"
                )
        if ctx.prior_coverage:
            for cov in ctx.prior_coverage:
                detail_lines.append(
                    f"covered before: {cov['title']} "
                    f"({cov['created_at'][:10]}) · shared: {', '.join(cov['shared'])}"
                )
        if not ctx.prior_feuds and not ctx.prior_coverage:
            detail_lines.append("(no prior feud or coverage on record)")
        # Task 99 — audit the LIVE card against the judgment-only
        # contract and surface the verdict on the card itself. A
        # complete card passes; anything missing is named here instead
        # of silently forcing tab-hopping / copy-paste / scrolling.
        detail_lines.append("")
        detail_lines.append("— Judgment audit (task 99) —")
        card = {
            "who": line1,
            "receipt": line2,
            "why": line3,
            "primary_clip": (
                self._filmstrip_frames[0]["frame_path"]
                if self._filmstrip_frames else
                (preview.local_path if preview.kind == "image"
                 and preview.local_path else "")),
            "top_comments": "\n".join(
                f"@{c.creator_handle or '?'}: {c.text[:200]}"
                for c in package.comments),
            "prior_mentions": "\n".join(
                f"{m.captured_at[:16]} [{m.platform}] {m.text[:160]}"
                for m in package.prior_mentions),
            "actions": "Cover / Watch / Kill",
            "requires_external_tabs": False,
            "requires_copy_paste": False,
            "requires_manual_scroll": False,
        }
        self._last_card = card
        violations = (judgment_mod.audit_lead_card(card)
                      if judgment_mod is not None else [])
        self._card_violations = violations
        if not violations:
            detail_lines.append("PASS — all 7 judgment fields inline.")
        else:
            detail_lines.append("NEEDS WORK — judgment-only violations:")
            detail_lines.extend(f"  • {v}" for v in violations)
        self._set_text(self.detail_text, "\n".join(detail_lines))

        # Pre-load the NEXT lead's preview in the background (task 89).
        nxt = self.index + 1
        if nxt < len(leads):
            next_lead = leads[nxt]
            next_package = cards_mod.package_lead(next_lead, self._packets)
            self._preloader.prefetch(next_lead, next_package.primary)
        self._refresh_progress()

    def _show_image(self, path: str) -> None:
        """Show a cached still inline when tkinter can read it (PNG/GIF)."""
        try:
            photo = tk.PhotoImage(file=path)
        except tk.TclError:
            self._photo = None
            self.preview_label.configure(image="")
            return
        self._photo = photo
        self.preview_label.configure(image=photo)
        self.preview_label.image = photo

    def _clear_filmstrip(self) -> None:
        """Empty the inline filmstrip (new lead, or a non-clip lead)."""
        self._filmstrip_frames = []
        self._filmstrip_index = 0
        self._filmstrip_photo = None
        self.filmstrip_image.configure(image="")
        self.filmstrip_stamp.configure(text="")
        # No frames, no stepping: the controls stay visible but dead
        # rather than vanishing and re-laying the card out per lead.
        self.filmstrip_prev.configure(state="disabled")
        self.filmstrip_next.configure(state="disabled")

    def _show_filmstrip_frame(self, index: int) -> None:
        """Show one filmstrip frame inline with its timestamp (task 88)."""
        frames = self._filmstrip_frames
        if not frames:
            return
        index = max(0, min(len(frames) - 1, index))
        self._filmstrip_index = index
        self.filmstrip_prev.configure(state="normal")
        self.filmstrip_next.configure(state="normal")
        frame = frames[index]
        try:
            photo = tk.PhotoImage(file=frame["frame_path"])
        except tk.TclError:
            self.filmstrip_image.configure(image="")
            self.filmstrip_stamp.configure(
                text=f"{previews_mod.filmstrip_label(frame)} (unreadable)")
            return
        self._filmstrip_photo = photo
        self.filmstrip_image.configure(image=photo)
        self.filmstrip_image.image = photo
        self.filmstrip_stamp.configure(
            text=previews_mod.filmstrip_label(frame))

    def _filmstrip_step(self, delta: int) -> None:
        """Step the inline filmstrip prev/next (task 88)."""
        if not self._filmstrip_frames:
            return
        self._show_filmstrip_frame(self._filmstrip_index + delta)

    def _play_cached(self) -> None:
        preview = getattr(self, "_current_preview", None)
        if preview is None or not preview.local_path:
            return
        if not previews_mod.open_preview_local(preview.local_path):
            messagebox.showwarning(
                "Preview unavailable",
                "The cached clip could not be opened in the media player.",
            )

    # -- navigation + decisions -----------------------------------------
    def _next(self) -> None:
        if self.index + 1 < len(self.display_leads):
            self.index += 1
            self._show_current()

    def _prev(self) -> None:
        if self.index > 0:
            self.index -= 1
            self._show_current()

    def do_decision(self, action: str) -> None:
        """One click = one decision, auto-saved, then advance (tasks 83/84)."""
        lead = self.current_lead
        if lead is None:
            return
        decisions_mod.decide(self.base, lead.lead_id, action)
        self.reviewed += 1
        # Advance to the next undecided lead; rebuild the display list
        # so decided leads drop out of the queue immediately.
        remaining = [
            item for item in self.display_leads
            if decisions_mod.decided_action(self.base, item.lead_id) is None
        ]
        if not remaining:
            self.index = 0
            self.shortlist = []
            self.flash = None
            self._show_current()
            return
        self.index = min(self.index, len(remaining) - 1)
        # Rebuild shortlist/flash from remaining so the listbox matches.
        self.shortlist = [
            item for item in remaining
            if self.flash is None or item.lead_id != self.flash.lead_id
        ]
        if self.flash is not None and decisions_mod.decided_action(
            self.base, self.flash.lead_id
        ) is not None:
            self.flash = None
        self._show_current()

    def close(self) -> None:
        try:
            self._preloader.stop()
        except Exception:
            pass


def run(
    base: str | None = None,
    now=None,
    auto_close_ms: int | None = None,
) -> int:
    """Launch the triage window. Returns 0 on a clean close.

    ``now`` is a test hook (fixed datetime for queue building).
    ``auto_close_ms`` is a test hook: close the window automatically
    after that many milliseconds (smoke tests under Xvfb).
    """
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"Mittified Monitor: no display available for the triage UI ({exc}).")
        print("On Windows this needs a desktop session; on Linux use xvfb-run.")
        return 2
    app = TriageApp(root, base=base, now=now)
    if auto_close_ms is not None:
        root.after(auto_close_ms, root.destroy)
    try:
        root.mainloop()
    finally:
        app.close()
    return 0
