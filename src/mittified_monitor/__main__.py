"""Thin entry point. PARENT-OWNED.

`python -m mittified_monitor` from src/ launches the tkinter triage UI.
`python -m mittified_monitor --sweep` runs one bounded headless sweep pass
(Windows Task Scheduler target; see MittifiedMonitor-Sweeps.xml).
`python -m mittified_monitor --miss-audit` runs the weekly miss-audit
(task 97) against recorded peer items in data/peer_items.jsonl.
`python -m mittified_monitor --pipeline` runs the whole end-to-end chain
in order against the data dir (MITTIFIED_DATA env, same as --sweep):
sweep -> graph -> gates -> scoring -> morning queue -> learning. Each
stage consumes the previous stage's real output files on disk
(packets.jsonl -> graph_state -> leads.jsonl -> scored leads -> queue ->
learning); a per-stage count line is printed, and if any stage raises,
the pipeline prints which stage failed with the error and exits non-zero
instead of silently skipping the stage.
"""

import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(_HERE)
_ROOT = os.path.dirname(_SRC)
for _p in (_SRC, os.path.join(_ROOT, "slices")):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _fixture_path() -> str:
    """Path to the s02 smoke-test fixture, frozen or from source.

    Frozen (PyInstaller one-folder), data files live under sys._MEIPASS
    (the _internal/ dir), NOT under the source tree — the old code built
    the path from _ROOT, so a frozen --sweep looked for
    dist/MittifiedMonitor/slices/s02_sweep/fixtures/... and died with
    FileNotFoundError (defect 6). Fall back to the source tree if the
    frozen path is missing (e.g. spec drift), so the failure stays loud
    instead of silently changing behaviour.
    """
    rel = os.path.join("s02_sweep", "fixtures", "sample_packets.jsonl")
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        frozen = os.path.join(sys._MEIPASS, rel)
        if os.path.exists(frozen):
            return frozen
    return os.path.join(_ROOT, "slices", rel)


def _run_sweep() -> int:
    from mittified_monitor.core.models import data_dir, utcnow
    from s02_sweep.config import load_config
    from s02_sweep.rss import RssAdapter
    from s02_sweep.sweep import RecordedSampleAdapter, SweepRunner

    base = data_dir()
    cfg = load_config(os.path.join(base, "config.ini"))
    adapters = []
    if cfg.has_section("mirrors"):
        for surface, value in cfg.items("mirrors"):
            # reddit/instagram values are names/handles, not URLs —
            # dedicated adapters below; the RSS loop must skip them.
            if surface in ("reddit", "instagram"):
                continue
            for url in (u.strip() for u in value.split(",")):
                if url:
                    adapters.append(RssAdapter(url, surface=surface))
    if cfg.has_section("x"):
        handles = [h.strip().lstrip("@")
                   for h in cfg.get("x", "handles", fallback="").split(",")
                   if h.strip()]
        if handles:
            from s02_sweep.fxtwitter import FxTwitterAdapter

            adapters.append(FxTwitterAdapter(handles))
    if cfg.has_section("tiktok"):
        handles = [h.strip().lstrip("@")
                   for h in cfg.get("tiktok", "handles", fallback="").split(",")
                   if h.strip()]
        per_handle = 10
        try:
            per_handle = cfg.getint("tiktok", "per_handle")
        except Exception:
            pass
        from s02_sweep.tiktok import TikTokAdapter

        adapters.append(TikTokAdapter(handles or None,
                                      per_handle=per_handle))
    if cfg.has_section("mirrors"):
        subs = [s.strip() for s in cfg.get("mirrors", "reddit",
                                           fallback="").split(",")
                if s.strip()]
        reddit_adapter = None
        if subs:
            from s02_sweep.reddit_arctic import ArcticShiftAdapter

            reddit_adapter = ArcticShiftAdapter(
                subs, window_hours=48, limit_per_subreddit=12)
            adapters.append(reddit_adapter)
        from s02_sweep.instagram import build_instagram_adapters

        adapters += build_instagram_adapters(cfg)
        from s02_sweep.facebook import FacebookAdapter, pages_from_config

        adapters.append(FacebookAdapter(pages_from_config(cfg)))
    else:
        reddit_adapter = None
    had_real_adapters = bool(adapters)
    if not adapters:
        # Packaging fix (2026-12-06): the no-mirrors fallback used to
        # feed the fixture through the real runner, storing fixture rows
        # as real packets in packets.jsonl. The fixture pass is a smoke
        # check only — run it against a throwaway scratch dir and store
        # nothing in the real data dir.
        import tempfile

        fixture = _fixture_path()
        scratch = tempfile.mkdtemp(prefix="mittified_fixture_smoke_")
        smoke = SweepRunner(base=scratch).run(
            [RecordedSampleAdapter("youtube", fixture)])
        print("No mirrors configured in config.ini — fixture smoke pass "
              "(scratch dir only; fixture rows are never stored as real "
              "packets).")
        print(f"fixture smoke: packets={smoke.total_packets} "
              f"blocked={smoke.blocked} "
              f"duplicates={smoke.duplicates} "
              f"failed_surfaces={smoke.failed_surfaces or 'none'}")
        return 0
    if had_real_adapters:
        # Stories FIRST (2026-12-07): stories are ephemeral (24h) and
        # do not depend on this pass's store, so they run before the
        # slow feeds — appended last they starved on the 900s budget
        # (proven live 2026-12-07: the IG stories adapter was skipped,
        # "time budget reached", in the pipeline run that proved the
        # wiring). The isolated read-only session is resolved once
        # from config ([sessions] storage_state under the data dir)
        # and passed to both builders; None when the file does not
        # exist yet, so the adapters keep their anonymous behaviour
        # until the human one-time login creates it (see
        # slices/s02_sweep/create_session.py). The sweep itself never
        # logs in and never writes the session file.
        # Source priority (Bushra, 2026-12-09): the whole adapter list
        # runs in her order — YouTube > Instagram > TikTok > X >
        # Facebook > News > Reddit > Podcasts. Comments run right
        # after their own surface's feeds (the 2026-12-06 dependency
        # is preserved: the YouTube comments adapter reads this
        # pass's fresh video ids from the store at poll time, and
        # TikTok comments reads this pass's clip packets). Reddit
        # comments run after the runner (collect function, explicit
        # dedupe) — see below.
        from s02_sweep.sessions import session_state_from_config
        from s02_sweep.stories import (
            build_facebook_stories_adapters,
            build_instagram_stories_adapters)

        _stories_session = session_state_from_config(cfg, base)
        _stories_adapters = build_instagram_stories_adapters(
            cfg, session_state=_stories_session)
        _stories_adapters += build_facebook_stories_adapters(
            cfg, session_state=_stories_session)
        if cfg.has_section("tiktok"):
            from s02_sweep.tiktok_stories import (
                TikTokStoriesAdapter, stories_from_config)

            if stories_from_config(cfg):
                _tt_handles = [
                    h.strip().lstrip("@")
                    for h in cfg.get("tiktok", "handles",
                                     fallback="").split(",")
                    if h.strip()]
                _stories_adapters.append(TikTokStoriesAdapter(
                    handles=_tt_handles or None))
        from mittified_monitor.core.store import JsonlStore as _JsonlStore

        def _cfg_int(section, key, default):
            try:
                return cfg.getint(section, key, fallback=default)
            except Exception:
                return default

        # YouTube community posts (2026-12-09): the channel RSS feeds
        # never list /post/ items, so the tab is fetched directly
        # (slices/s02_sweep/youtube_community.py). Channel ids come
        # from the same [mirrors] youtube feed URLs as the RSS feeds.
        # Appended BEFORE the comments adapter so the stable priority
        # sort keeps comments after ALL of YouTube's feeds.
        from s02_sweep.youtube_community import (
            YoutubeCommunityAdapter, channels_from_config)

        _community_channels = channels_from_config(cfg)
        if _community_channels:
            adapters.append(YoutubeCommunityAdapter(
                _community_channels,
                max_posts_per_channel=_cfg_int(
                    "youtube_community", "max_posts_per_channel", 5)))
        from s02_sweep.youtube_comments import YoutubeCommentsAdapter

        adapters.append(YoutubeCommentsAdapter(
            max_videos=_cfg_int("youtube_comments", "max_videos", 30),
            max_comments_per_video=_cfg_int(
                "youtube_comments", "max_comments_per_video", 50),
            window_hours=_cfg_int(
                "youtube_comments", "window_hours", 24)))
        if cfg.has_section("tiktok"):
            from s02_sweep.tiktok_comments import (
                TikTokCommentsAdapter, comments_from_config,
                videos_from_clip_packets)

            _tt_enabled, _tt_per_video = comments_from_config(cfg)
            if _tt_enabled:
                _clip_rows = _JsonlStore("packets", base=base).read_all()
                adapters.append(TikTokCommentsAdapter(
                    videos=videos_from_clip_packets(
                        _clip_rows, now=utcnow(),
                        window_hours=_cfg_int(
                            "tiktok", "comments_window_hours", 24),
                        max_items=_cfg_int(
                            "tiktok", "comments_max_videos", 30)),
                    max_comments_per_video=_tt_per_video,
                    max_videos=_cfg_int(
                        "tiktok", "comments_max_videos", 30)))
        # Order the pass in Bushra's source priority (stable sort, so
        # a comments adapter appended after its surface's feeds stays
        # after them). Stories go first as a block, ordered by the
        # same priority within it (IG > TikTok > FB).
        from s02_sweep.sweep import sort_adapters_by_priority

        adapters = sort_adapters_by_priority(adapters)
        adapters[0:0] = sort_adapters_by_priority(_stories_adapters)
    # Sweep caps come from config.ini [sweep] (defaults match the
    # SweepRunner defaults) so the total budget grows with the feed set
    # instead of starving later feeds on a fresh dir.
    def _sweep_int(key, default):
        try:
            return cfg.getint("sweep", key)
        except Exception:
            return default

    # Snapshot for the comments/stories landed-counts line below.
    _before_counts: dict = {}
    if had_real_adapters:
        for _row in _JsonlStore("packets", base=base).read_all():
            _key = (_row.get("platform"), _row.get("kind"))
            _before_counts[_key] = _before_counts.get(_key, 0) + 1

    report = SweepRunner(
        base=base,
        max_items_per_surface=_sweep_int("max_items_per_surface", 50),
        max_items_total=_sweep_int("max_items_total", 200),
        time_budget_s=float(_sweep_int("time_budget_seconds", 900)),
    ).run(adapters)
    if had_real_adapters and reddit_adapter is not None:
        # Reddit comments: the collect function appends without dedupe,
        # so fetch directly and store only ids not already present
        # (same rule as the runner). A failure here must not fail the
        # sweep stage — the main pass already succeeded.
        try:
            from s02_sweep.reddit_arctic import post_ids_from_packets
            from mittified_monitor.core.models import to_dict

            _store = _JsonlStore("packets", base=base)
            _seen = {r.get("packet_id") for r in _store.read_all()
                     if r.get("packet_id")}
            # Fresh-only + capped (2026-12-09): the old call returned
            # all 165 stored post ids and ground the sweep.
            _post_ids = post_ids_from_packets(
                _store.read_all(), now=utcnow(),
                window_hours=_cfg_int("reddit_comments", "window_hours", 24),
                max_posts=_cfg_int("reddit_comments", "max_posts", 30))
            for _packet in reddit_adapter.fetch_comments(
                    _post_ids, limit_per_post=25,
                    max_consecutive_timeouts=_cfg_int(
                        "reddit_comments", "max_consecutive_timeouts", 3)):
                if _packet.packet_id and _packet.packet_id in _seen:
                    continue
                _store.append(to_dict(_packet))
                if _packet.packet_id:
                    _seen.add(_packet.packet_id)
            if getattr(reddit_adapter, "comments_breaker_tripped", False):
                print("reddit-comments: circuit breaker tripped — "
                      "consecutive Arctic Shift timeouts; comments "
                      "phase stopped early for this sweep")
        except Exception as exc:  # noqa: BLE001 — contained, reported
            print(f"reddit-comments: failed ({type(exc).__name__}: {exc})")
    if had_real_adapters:
        _after_counts: dict = {}
        for _row in _JsonlStore("packets", base=base).read_all():
            _key = (_row.get("platform"), _row.get("kind"))
            _after_counts[_key] = _after_counts.get(_key, 0) + 1
        _landed = {
            f"{p}/{k}": _after_counts.get((p, k), 0)
            - _before_counts.get((p, k), 0)
            for (p, k) in (("youtube", "comment"), ("tiktok", "comment"),
                           ("reddit", "comment"), ("tiktok", "story"),
                           ("instagram", "story"), ("facebook", "story"))}
        print("comments+stories landed: " + ", ".join(
            f"{k}={v}" for k, v in _landed.items()))
    for outcome in report.outcomes:
        print(f"{outcome.surface}: {outcome.status}"
              + (f" ({outcome.reason})" if outcome.reason else ""))
    print(f"packets={report.total_packets} blocked={report.blocked} "
          f"failed_surfaces={report.failed_surfaces or 'none'}")
    return 0


def _run_miss_audit() -> int:
    from mittified_monitor.core.store import JsonlStore
    from s10_learning.learning import Weights
    from s10_learning.miss_audit import (PeerItem, apply_miss_report,
                                         audit_misses)

    base = os.environ.get("MITTIFIED_DATA") or None
    ours = set()
    for rec in JsonlStore("leads", base=base).read_all():
        ours.update(str(e).strip().lower() for e in rec.get("entities", []))
    peer_rows = JsonlStore("peer_items", base=base).read_all()
    if not peer_rows:
        print("No peer items in data/peer_items.jsonl — nothing to audit.")
        return 0
    peers = [PeerItem(peer=r.get("peer", ""), title=r.get("title", ""),
                      entities=r.get("entities", []), slang=r.get("slang", []),
                      region=r.get("region", ""),
                      published_at=r.get("published_at", ""),
                      views=r.get("views", 0)) for r in peer_rows]
    # Missed creators are the entities of stories we never covered;
    # audit_misses already checks coverage against our lead entities.
    # Do NOT seed this from graph_state: the graph holds competitor
    # creators we merely observed as packets (e.g. Khabri 2.0), and
    # filtering by them would hide real misses.
    known = set()
    report = audit_misses(ours, peers, known, [])
    summary = apply_miss_report(
        Weights(), report,
        candidate_store=JsonlStore("candidates", base=base),
        audit_store=JsonlStore("miss_audits", base=base))
    print(f"checked_peers={report.checked_peers} "
          f"missed_items={report.missed_items} "
          f"missed_creators={report.missed_creators} "
          f"missed_slang={report.missed_slang} "
          f"missed_clusters={report.missed_clusters}")
    print(f"applied: {summary}")
    return 0


def _store_rows(name: str, base: str) -> list[dict]:
    """All rows of one JSONL store ([] when the file does not exist yet)."""
    from mittified_monitor.core.store import JsonlStore

    return JsonlStore(name, base=base).read_all()


def _latest_rows(rows: list[dict], key: str) -> dict[str, dict]:
    """Latest row per id from an append-only store (later rows win)."""
    latest: dict[str, dict] = {}
    for row in rows:
        if isinstance(row, dict) and row.get(key):
            latest[str(row[key])] = row
    return latest


def _pick(result, keys, fallback):
    """A count from a stage's return value when it carries one.

    Accepts a dict (``result[key]``) or an object (``result.key``); anything
    else falls back to the on-disk count the caller computed. The on-disk
    files stay the ground truth for the printed counts.
    """
    for key in keys:
        if isinstance(result, dict) and key in result:
            return result[key]
        value = getattr(result, key, None)
        if value is not None:
            return value
    return fallback


def _fail(stage: str, exc: BaseException) -> int:
    print(f"pipeline FAILED at stage {stage}: "
          f"{type(exc).__name__}: {exc}")
    return 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mittified_monitor")
    parser.add_argument("--sweep", action="store_true",
                        help="run one bounded headless sweep pass")
    parser.add_argument("--miss-audit", action="store_true",
                        help="run the weekly miss-audit (task 97)")
    parser.add_argument("--pipeline", action="store_true",
                        help="run the end-to-end pipeline: sweep -> graph -> "
                        "gates -> scoring -> morning queue -> learning")
    parser.add_argument("--skip-sweep", action="store_true",
                        help="with --pipeline: skip the sweep stage and "
                        "rebuild graph/gates/scoring/queue/learning over "
                        "the packets already saved in the data dir "
                        "(2026-12-08: recovers a sweep killed mid-pass "
                        "without re-fetching)")
    return parser


def _run_pipeline(skip_sweep: bool = False) -> int:
    """Run sweep -> graph -> gates -> scoring -> queue -> learning.

    Each stage consumes the previous stage's real output files in the
    data dir (MITTIFIED_DATA env, same as --sweep). Per-stage counts are
    read back from the files on disk so the printed numbers are verifiable
    against them; the queue length comes from the returned MorningQueue.
    Any stage raising stops the pipeline with a non-zero exit — no stage
    is ever silently skipped.
    """
    from mittified_monitor.core.models import data_dir

    base = data_dir()

    # 1. Sweep — reuse the existing logic, do not duplicate it.
    # --skip-sweep rebuilds over the packets already on disk (a sweep
    # killed mid-pass, e.g. the 2026-12-08 evening run): the graph /
    # gates / scoring / queue stages below read packets.jsonl as-is.
    if skip_sweep:
        packets = _store_rows("packets", base)
        print(f"sweep: skipped (--skip-sweep), "
              f"packets={len(packets)} on disk")
    else:
        try:
            _run_sweep()
        except Exception as exc:
            return _fail("sweep", exc)
        packets = _store_rows("packets", base)
        print(f"sweep: packets={len(packets)}")

    # 2. Graph — packets.jsonl -> graph_state snapshots.
    try:
        from s03_graph.graph import run_graph_stage

        run_graph_stage(base)
    except Exception as exc:
        return _fail("graph", exc)
    snapshots = [r for r in _store_rows("graph_state", base)
                 if r.get("type") == "snapshot"]
    if snapshots:
        latest = snapshots[-1]
        nodes = len(latest.get("nodes", []))
        edges = len(latest.get("edges", []))
    else:  # no snapshot rows: count node/edge-shaped rows directly
        rows = _store_rows("graph_state", base)
        nodes = sum(1 for r in rows if "canonical_name" in r)
        edges = sum(1 for r in rows if "src" in r and "dst" in r)
    print(f"graph: nodes={nodes} edges={edges}")

    # 3. Gates — graph/packets -> clusters + gated leads.jsonl.
    # The stage writes one audit row per cluster evaluated to
    # gated_stories.jsonl (it writes no clusters.jsonl store); leads are
    # counted by latest row per lead_id because later stages append
    # updated Lead rows to the same append-only store. The gates stage
    # also runs s05 spillover detection on the kept packets (after
    # clustering/dedupe, before admission) and writes
    # spillover_events.jsonl for the scoring stage.
    try:
        from s07_gates.gates import run_gates_stage

        gates_result = run_gates_stage(base)
    except Exception as exc:
        return _fail("gates", exc)
    clusters = _store_rows("gated_stories", base)
    leads = _latest_rows(_store_rows("leads", base), "lead_id")
    admitted = [l for l in leads.values()
                if not l.get("blocked_reason")
                and l.get("status") != "quarantined"]
    quarantined = [l for l in leads.values()
                   if l.get("blocked_reason")
                   or l.get("status") == "quarantined"]
    print(f"gates: clusters={len(clusters)} admitted={len(admitted)} "
          f"quarantined={len(quarantined)} "
          f"spillover_events={gates_result.get('spillover_events', 0)}")

    # 4. Scoring — gated leads -> Lead.score / Lead.signal_to_noise.
    try:
        from s08_scoring.scoring import run_scoring_stage

        scoring_result = run_scoring_stage(base)
    except Exception as exc:
        return _fail("scoring", exc)
    leads = _latest_rows(_store_rows("leads", base), "lead_id")
    scored = [l for l in leads.values()
              if l.get("score") or l.get("signal_to_noise")]
    avg = (sum(float(l.get("score") or 0) for l in scored) / len(scored)
           if scored else 0.0)
    print(f"scoring: leads_scored={len(scored)} avg_score={avg:.2f} "
          f"spillover_boosted="
          f"{scoring_result.get('spillover_boosted_leads', 0)}")

    # 5. Triage queue — scored leads -> morning queue (task 81).
    try:
        from s09_triage.queue import build_morning_queue

        queue = build_morning_queue(base=base)
    except Exception as exc:
        return _fail("queue", exc)
    print(f"queue: length={len(queue.shortlist)} "
          f"considered={queue.total_considered}")

    # 5b. View tracking — re-check tracked videos' view counts so
    # learning (step 6) can learn from objective outcomes. The stage
    # raises nothing and backs off failed videos for 24h; a network
    # failure here must never fail the pipeline, so the import is
    # guarded too and learning proceeds on the stored series.
    try:
        from s10_learning.view_tracking import run_view_tracking_stage

        run_view_tracking_stage(base)
    except Exception as exc:  # noqa: BLE001 - view data is best-effort
        print(f"view-tracking: skipped ({exc})")

    # 6. Learning — decisions + leads -> gap findings / weight updates.
    # Decisions live in the decisions store; gap candidates in
    # gap_candidates.jsonl (the stage's own store). If the stage returns
    # a report dict/object carrying the counts, prefer those.
    try:
        from s10_learning.learning import run_learning_stage

        result = run_learning_stage(base)
    except Exception as exc:
        return _fail("learning", exc)
    decisions_seen = _pick(result, ("decisions_seen", "decisions"),
                           len(_store_rows("decisions", base)))
    gaps_found = _pick(result, ("gaps_found", "gaps", "gap_videos"),
                       len(_store_rows("gap_candidates", base)))
    print(f"learning: decisions_seen={decisions_seen} "
          f"gaps_found={gaps_found}")

    print(f"pipeline OK: packets={len(packets)} nodes={nodes} "
          f"edges={edges} leads={len(leads)} queue={len(queue.shortlist)}")
    return 0


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()
    if args.pipeline:
        return _run_pipeline(skip_sweep=args.skip_sweep)
    if args.sweep:
        return _run_sweep()
    if args.miss_audit:
        return _run_miss_audit()
    try:
        from .ui.shell import run  # type: ignore
    except Exception as exc:  # shell not built yet
        print(f"Mittified Monitor: triage UI not built yet ({exc}).")
        print("Slices live under slices/; run slice tests with pytest.")
        return 0
    return run()


if __name__ == "__main__":
    sys.exit(main())
