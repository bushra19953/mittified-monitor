# s03_graph — Pillar 2: Self-Evolving Graph & Rising-Creator Hunting (tasks 21–30)

## What it does

- **Living weighted graph** (`graph.py`): co-mention / reply / roast bumps
  raise edge weight; every edge decays on a 30-day half-life; dead edges are
  pruned and silent nodes fade to cold storage. Active slots are EARNED by
  recent breakout velocity or spillover to an active node — there is no VIP
  whitelist, and `pin_vip()` exists only to refuse loudly (task 22).
- **Robust baselines** (`baselines.py`): median + MAD only, rolling 20-video
  window (task 26). Mean/std are never used.
- **Velocity** (`velocity.py`): breakout score = views-per-hour / rolling
  20-video median (task 25); 1st-hour acceleration for minutes 15–60
  (task 27); comment-to-view + early share velocity authenticity check
  (task 28).
- **Discovery** (`discovery.py`): unindexed creators from @mentions,
  description credits, pinned comments, News/TV tags (task 23); a
  `DiscoveryBudget` that reserves 40% of each cycle for rising 10k–200k
  creators and starved biomes — reserved slots never go to the stale core
  loop (task 24).
- **Probation** (`probation.py`): 14-day watchlist on view-to-subscriber
  spikes (task 29); graduation after two INDEPENDENT spikes (different
  video, ≥ 24h apart); demotion after five consecutive sub-median uploads
  (task 30).
- **Loaders** (`loaders.py`): `Table data.csv`-shaped entity exports and
  transcript manifests. The real 1,368-entity corpus is NOT in this
  workspace; loaders fail loudly with directions when it is absent.
  Fixtures under `fixtures/` are invented stand-ins, labelled `fixture`.

## Run the tests

```powershell
# from this directory, using the project venv (created at ..\..\.venv)
..\..\.venv\Scripts\python.exe -m pytest tests\ -q
```

78 tests, fixtures only, no network calls, no real handles.

## Notes / known limits

- Decay is incremental and persisted (`last_decay_at` in the snapshot), so
  repeated `decay()` calls for the same moment cannot double-decay.
- `DiscoveryBudget` reports unspent reserved slots (`reserved_unused`);
  it never silently reassigns them to stale-loop creators.
- The `@a-b` handle shape is parsed as `@a` (longest valid prefix);
  callers should validate candidates against known handles before
  recruiting.
- Slice-local thresholds live as module constants (see each module header)
  so they can be inspected/overridden in plain text.
- Early-trend layer (2026-12-06, `mention_velocity.py`): mention velocity
  is measured on PUBLISHED dates, never captured dates (all 413 live
  packets were captured in 17 minutes); RSS carries no view counts, so
  view velocity is never faked from mentions. Entities match on word
  boundaries; the 2-letter roster node "AI" is stoplisted (it matched
  "said"/"against" in 152 packets and faked 9 correlated stories).
