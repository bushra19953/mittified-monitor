# Human workflow: login-walled surfaces (Instagram, X, Facebook)

The app never logs into Instagram, X, or Facebook and never scrapes
them. When a post on one of those surfaces matters, **you** open it in
your own browser and **Gemini Web** reads it there. The app only moves
the URL from your paste to a reading batch, and your answer back into a
packet. Nothing in this loop touches a login, a cookie, or a scraper.

## 0. One-time setup (per Command Prompt window)

Tell the commands where your data folder is. Replace the path with the
folder that holds your `packets.jsonl` (on this machine it is the
project's `data_live` folder):

```cmd
set MITTIFIED_DATA=C:\path\to\mittified_monitor\data_live
```

If you skip this, the commands use `%LOCALAPPDATA%\MittifiedMonitor`
instead. Every command below is run from the project folder
(`mittified_monitor`) with the project Python:

```cmd
.venv\Scripts\python.exe slices\s02_sweep\bookmark_cli.py <command> ...
```

## (a) Paste a post: `enqueue`

You saw a post on Instagram, X, or Facebook that the sweep cannot see.
Copy its URL from your browser address bar and paste it into this
command. `--handle` is who posted it, `--reason` is why it matters:

```cmd
.venv\Scripts\python.exe slices\s02_sweep\bookmark_cli.py enqueue --url "https://www.instagram.com/reel/XXXX/" --handle duckybhai --surface instagram --reason "login wall — Ducky replies to Rajab"
```

Rules:

- The URL must start with `http://` or `https://`. Paste the full URL
  from the address bar; never type a URL from memory.
- `--surface` is one of: `instagram`, `x`, `facebook` (the walled
  ones), or `youtube`, `news`, `tiktok`, `reddit`, `podcasts`.
- The command prints a bookmark id like `bm-20251522`. Keep it — you
  need it in step (d).

What this writes: one row in
`<data folder>\bookmark_queue.jsonl`. That file is the queue; the
command is just the safe way to append to it. Do not edit the file by
hand.

See what is still open:

```cmd
.venv\Scripts\python.exe slices\s02_sweep\bookmark_cli.py list
```

## (b) Run the pipeline — it exports your reading batch

```cmd
set PYTHONPATH=src;slices
.venv\Scripts\python.exe -m mittified_monitor --pipeline
```

Open the export in `<data folder>\gemini_batches\`:

- `gemini-bookmark-001.md` — the paste-ready text (open this one).
- `gemini-bookmark-001.json` — the same items as data.

Each batch holds **at most 5 bookmarks**. If you queued more, there
is a `gemini-bookmark-002.md`, and so on. Each item shows the surface,
who posted it, the URL, why you queued it, and a checklist of what to
check. The batch contains **no post text** — the app never saw the
post, and it does not pretend otherwise.

## (c) Ask Gemini Web — verbatim

1. Open [gemini.google.com](https://gemini.google.com) in your own
   browser, signed in as yourself.
2. Open the post URL from the batch in another tab (you are logged in
   there, so you can see it).
3. Copy the whole `gemini-bookmark-001.md` file contents and paste
   them into Gemini, then add this line at the end:

> I have opened each URL above in my browser. For each item, answer
> in plain text: what the post says (quote it), who posted it, when
> it was posted, what claim or drama it is about, any receipts inside
> it (screenshots, clips, links), and whether the other side has
> replied. If a post is deleted or will not open, say so. Do not
> guess — only report what you can see.

4. Read Gemini's answer. **You** decide what is true: Gemini read the
   page, you judge it. If anything looks wrong, open the post yourself
   and check before you record anything.

## (d) Put the answer back: `record`

One `record` command per bookmark, using the id from step (a):

```cmd
.venv\Scripts\python.exe slices\s02_sweep\bookmark_cli.py record --item-id bm-20251522 --verdict confirmed --summary "Ducky says the feud is over and shows the messages." --submitted-by zubair
```

`--verdict` is one of:

- `confirmed` — real post, worth tracking. **Only this verdict**
  writes a packet (see below).
- `unconfirmed` — you could not verify what it says.
- `dead` — the post is deleted or will not open.
- `not_a_story` — you read it, there is nothing there.

`--summary` is what the post actually says, **in your own words** —
what Gemini showed you, as you understood it. Add `--receipt <URL>`
once per receipt you saw inside the post (repeat the flag for more
than one).

What happens:

- Your finding is saved to `<data folder>\gemini_findings.jsonl`.
- The bookmark is marked resolved, so the next pipeline run **stops
  exporting it**. A bookmark you already answered never comes back.
- `confirmed` only: a packet is written to `packets.jsonl` with the
  post's URL, surface, and handle, and your summary as its text. It is
  marked `origin: gemini_web_human_reading` and `evidence: rumor` —
  a human summary is **not** a primary receipt, so it can never
  inflate a score.
- The next `--pipeline` run clusters and gates that packet like any
  other. It becomes a **lead only if the gates pass** — a lone
  uncorroborated post is quarantined (`isolated_single_clip_no_spillover`)
  until another surface backs it up. That is the system working, not a
  failure.

If you only want to mark a bookmark checked without recording a
finding:

```cmd
.venv\Scripts\python.exe slices\s02_sweep\bookmark_cli.py resolve --item-id bm-20251522 --note "read, nothing new"
```

## (e) What is manual, what is automatic

| Step | Who does it |
| --- | --- |
| Finding the post, copying its URL | You (manual) |
| `enqueue` — queueing the URL | You (one command) |
| Pipeline sweep, graph, gates, scoring | Automatic |
| Exporting the ≤5-item Gemini batch | Automatic |
| Opening the post, reading it in Gemini Web | You (manual, your browser) |
| Judging whether Gemini's answer is true | You (manual — judgment only) |
| `record` — saving the finding | You (one command) |
| Writing the packet, gating it into a lead | Automatic (next pipeline run) |

What never happens: no login automation, no scraping of Instagram /
X / Facebook, no fake accounts, no proxies, no paid API calls, no
copy-pasting of URLs between tabs beyond the two pastes above
(batch into Gemini, answer into `record`). Your effort is judgment
only — the app does the moving, the filing, and the gating.
