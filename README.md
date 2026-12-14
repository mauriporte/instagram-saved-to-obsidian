# Instagram saved → Obsidian

Turn the posts you save on Instagram into useful notes, every day, automatically.

You save a reel because it shows a GitHub repo, a tool, a place to visit, a quote that hit you or a song.
Then it sits in «Saved» forever. This script reads your **saved collections** (read-only), works out
what each post is actually about and files it in your **Obsidian** vault, with an optional
**Home Assistant** notification for the ones you want to act on.

| Mode | What you get in the note |
| --- | --- |
| `idea` | What the tool/repo is (exact URL), how it fits **your** setup, concrete implementation steps, effort/value. Non-tech posts are skipped. |
| `plan` | What, where (with a map link), when, price, practical tips. |
| `personal` | The exact quote / key sentence and the core message. |
| `growth` | Personal development: the idea, how to put it into practice (steps) and how it fits your life. |
| `music` | Artist, song and a link to listen. |
| `concert` | A moment from a concert you attended: the song (matched against that night's setlist.fm setlist, shown with the clip's song in bold), date, venue, sources. One subfolder per city. |
| `tattoo` / `art` | The picture, who made it (the poster, credited in the caption or tagged) and their studio/gallery with a map link. The post's poster, tags and location tag are fetched for this. |
| `fun` | One line and the joke's text, no analysis. |
| `odd` | What the post is, why it is strange, plus the transcript of any speech. |
| `food`, `learn`, `home`, `general` | Recipe; course/topic with sign-up; home ideas; a short summary. |
| `private` | One neutral, non-explicit line. |

Each collection is mapped to a mode in `config.json`, in priority order. Two posts that end up with the same title get
numbered notes (`Schism`, `Schism (2)`…); a note is never overwritten by another post's note.

## How it works

1. **Instagram, read-only** — [instagrapi](https://github.com/subzeroid/instagrapi) with a saved session
   (no password stored, no likes/follows/comments, human-like pauses). The full list of each collection is
   read once and cached; daily runs only fetch the newest page.
2. **Understanding the post** — caption + transcript of the audio with
   [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (GPU if available) + a few frames, so
   on-screen text such as repo names or addresses is read too.
3. **Brain** — [Claude Code](https://docs.anthropic.com/en/docs/claude-code) in headless mode
   (`claude -p` with a JSON schema, can web-search to confirm a repo or a place). If it fails, for example
   because you are out of usage, it falls back to a local model in [Ollama](https://ollama.com).
   Set `"brain": "ollama"` to use only the local model (no Claude plan needed).
   Optional self-learning (`"learner_dir"`): `learn.py` adds the lessons in `<learner_dir>/<job>/lessons.md` to every
   prompt, records each note it writes, and once a day logs what you did to those notes (edited, ticked, moved,
   deleted) to `<job>/signals.jsonl` for a nightly learner to turn into new lessons. `python learn.py eval <job>`
   scores the model on `<job>/eval.jsonl` (with or without the lessons).
4. **Output** — one Markdown note per post with front-matter, one index note per mode (an Obsidian `base`
   table), and one daily Home Assistant notification for `idea`/`plan` items.

Every run processes all **new** saves plus up to `backlog_per_run` older ones, so a big backlog is
worked through gradually instead of hammering Instagram (or your Claude usage) in one go.

## Setup

```bash
git clone https://github.com/mauriporte/instagram-saved-to-obsidian
cd instagram-saved-to-obsidian
python -m venv venv && venv/Scripts/pip install -r requirements.txt    # Linux/macOS: venv/bin/pip
# NVIDIA GPU (optional): venv/Scripts/pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12>=9,<10"
cp config.example.json config.json   # then edit it
```

- **Instagram session**: log into instagram.com in your browser, copy the `sessionid` cookie and run
  `python import_session.py`. (`login.py` does a username/password/2FA login instead; the password is not saved.)
  **Recommended:** be signed out of every other Instagram session first — the mobile app, other browsers and any other
  Instagram integration (Beeper, for example). Several sessions reading at once is what gets an account flagged and the
  session cut off.
- **Claude Code** must be installed and logged in (`claude` on PATH). Ollama is optional.
- **Home Assistant** (optional): a long-lived token in the environment variable named in
  `home_assistant.token_env` (default `HA_TOKEN`).

Try it without writing anything:

```bash
python ideas.py --dry-run --backlog 2
```

Then schedule it daily (Windows Task Scheduler, cron, …): `python ideas.py`.

## Configuration (`config.json`)

| Key | Meaning |
| --- | --- |
| `owner`, `language` | Who saved the posts and the language of the notes. |
| `profile` | A few lines about you and your setup, so ideas are judged for fit. |
| `vault`, `notes_subfolder`, `home_note` | Where the notes go; `home_note` (optional) gets a link to each index. |
| `assets_subfolder`, `picture_modes` | Where saved pictures go (default `90-assets/instagram`) and which modes show them (default plan, personal, music; videos give one frame, carousels up to 4). |
| `collections` | `[collection name, mode]` pairs in priority order (names match ignoring case/accents). |
| `concerts` | Optional one-off concert collections, by display name: `{"instagram": name on Instagram, "as": collection its notes are filed under, "folder": subfolder, "when", "where", "setlist": [...], "setlist_url", "links": [...]}`. The setlist is given to Claude to identify each clip's song. A regular `concert` collection finds all of this per post instead. |
| `calendar` | `{"entity": "calendar.x", "collections": [...], "optional": [...]}`: dated events from `collections` go to that calendar (a post without a clear date triggers a notification); `optional` collections add only their dated events and never warn (e.g. travel ideas that are mostly places). |
| `modes` | Optional overrides per mode: `folder`, `emoji`, `notify`, `about`. |
| `backlog_per_run`, `max_new_per_run` | How many older / new items per run. |
| `order` | `"oldest"` (default) or `"newest"`: which saves go first. `--oldest-first` / `--newest-first` override it for one run. |
| `scan_button` | Optional Home Assistant `input_button`: pressing it makes `links.py` start a scan (if none is running). Progress is published as `sensor.insta_ideas_escaneo`. |
| `continuous_switch` | Optional Home Assistant `input_boolean`: while on, `links.py` starts a new scan as soon as the last one ends (reusing an Instagram sync less than 6 h old); it turns itself off when a scan completes nothing. |
| `auto_scan_minutes` | Optional: `links.py` starts a normal scan (Instagram sync + new posts) this often, so saves never pile up. The first one comes one interval after start. |
| `model_entity` | Optional Home Assistant `input_select` with the Ollama model for the notes, read before every post (default: `ollama.model`). `qwen3.5:4b` is called without its own `num_ctx`, so it shares the runner other apps already loaded. |
| `big_from_entity`, `big_to_entity` | Optional `input_datetime` helpers (time only): a selected model with `9b` in its name is only used inside this window (default 04:00-06:00); outside it the notes use `qwen3.5:4b`. |
| `big_num_ctx` | Context for any model other than `qwen3.5:4b` (default 4096). Before each such call the 4B is unloaded and the model must sit fully in VRAM (`/api/ps`: `size_vram` = `size`), or the post uses the 4B instead: nothing of the LLM runs on the CPU. |
| `house_job_secret`, `house_job_host` | Optional: a file holding a Home Assistant webhook ID. A failed scan is posted there (`job` `insta-scan`, `phase` `end`, `rc` 1, `interval` true) for a jobs timeline. One try, 5 s, never fails the scan. |
| `nine_mode_url` | Optional: base URL of a GPU-exclusive service (`POST /9b/on?caller=`, `/9b/off`, `GET /9b/status`). Before a non-4B call the scan asks for the lock (200 = GPU cleared, 503 = use the 4B); it releases it when done, and a 4B post waits up to 60 min while another caller holds it. |
| `collection_entity` | Optional Home Assistant `input_select`: 1st option = all collections (in priority order), the others = one collection name each; scans then sync and process only that collection. `--only NAME` overrides it. |
| `order_entity` | Optional Home Assistant `input_select` that overrides `order`: its 1st option means oldest first, its 2nd newest first. |
| `home_assistant`, `ollama` | URLs, token variable and fallback model. |

## Notes

- Uses Instagram's private API through instagrapi; keep the frequency low (once a day) and read-only.
  Use at your own risk with your own account.
- Note headings are in Spanish for now (`Qué es`, `Cómo implementarlo`, …); PRs welcome.

## License

MIT

## Links → ideas (`links.py`)

Send any link and it is filed as an idea, with the same analysis, note format and per-idea notification:

- **Inputs** (`config.json` → `links`):
  - `todo`: a Home Assistant to-do list (e.g. a Local To-do called "Ideas: enlaces"). Add an item with a link from
    the app or the web; it is ticked when processed, with the idea's title added to it.
  - `beeper_chats` + `beeper_token`: chat titles in Beeper Desktop, e.g. Beeper's own "Note to self" (on the phone
    too). Every new link posted there is processed and answered with "💡 Idea guardada: …". Covers every network
    Beeper bridges, no bots needed. Get the token with `python beeper_auth.py` (OAuth with Beeper Desktop: approve
    the request it opens; the token lasts 30 days, and links.py sends a Home Assistant notification when it expires).
  - Karakeep: a `karakeep.json` next to `config.json` with `{"url": "http://<karakeep>:3000", "api_key": "…"}` (an
    API key from Karakeep Settings → API Keys; keep the file private). Every bookmark's link is processed once, oldest
    first, `karakeep_per_cycle` per cycle (default 3, in `links`). A bookmark in a Karakeep list named like a
    collection ("Planes", "Quotes"…) is filed there, else in `collection`. Processed bookmarks get the tag
    `insta-ideas`. Only the link and list names are used; Karakeep's titles, notes and crawled text are not.
- **Per link**: Instagram posts use the saved session; anything yt-dlp downloads (YouTube, TikTok, X…) is transcribed
  (audio) and sampled (frames), downloaded as separate audio and video files so no ffmpeg is needed; other pages
  (articles, GitHub) are read by Claude with WebFetch. Links are always filed, even if judged not relevant.
- **Run**: `python links.py` keeps watching (every `interval` seconds, default 120; Whisper is released between
  links); `--once` for a single pass; `--url <link>` for one link. `links-watch.vbs` starts it hidden at logon (put a
  copy in the Startup folder).

```json
"links": {"todo": "todo.ideas_enlaces", "collection": "Enlaces", "interval": 120,
          "beeper_url": "http://localhost:23373", "beeper_token": "", "beeper_chats": ["Note to self"]}
```

## Ideas outside Obsidian (`vault_sync.py`)

Run by `links.py` on every cycle (or once with `python vault_sync.py`):
- **Home Assistant list** (`config.json` → `ideas_todo`, e.g. a Local To-do "Ideas"): one item per idea note, with
  summary, effort/value and link. Ticking it marks the note `hecha`; deleting it marks it `descartada`; closing the note
  in Obsidian (status hecha/descartada) ticks the item.
- **`20-dashboards/Dashboards.md`**: the ideas and projects as plain Markdown tables (ideas to review, quick wins, all,
  projects), for viewers that do not run Obsidian Bases, such as Home Assistant's notes panel. Rewritten only when it
  changes.
- **`sensor.ideas_nuevas`** (pushed to Home Assistant every cycle): the number of open ideas, with each one's title,
  summary, effort/value and its vault path. A Markdown card can list them as links that open the note in the
  [Notes Vault](https://github.com/FezVrasta/ha-notes-vault) panel: `[{{ i.title }}](/notes-vault?path={{ i.path | urlencode }})`.
