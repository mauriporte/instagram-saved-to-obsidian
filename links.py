"""Links → idea notes: any link you send is analysed and filed like the Instagram «Work» ideas.

Inputs (both optional, set in config.json → "links"):
  - a Home Assistant to-do list (e.g. todo.ideas_enlaces): add an item with a link; it is ticked when processed.
  - Beeper Desktop chats by title (e.g. a Telegram/WhatsApp group «Ideas» with only you): every link posted there,
    by you or anyone, is processed and answered in the chat with the idea's title. Needs a Beeper Desktop API token.
  - Karakeep bookmarks (karakeep.json next to config.json: {"url", "api_key"}): each bookmark's link, filed in the
    collection named by its Karakeep list (default as below); processed ones get the tag «insta-ideas».
  - Nextcloud Talk rooms (talk.json next to config.json: {"url", "user", "app_password", "rooms": [token]}), e.g.
    «Note to self»: like Beeper, every link posted there is processed and answered in the room.
Per link: Instagram posts use the saved Instagram session; anything yt-dlp can download (YouTube, TikTok, X, …) is
transcribed with Whisper plus a few frames; other pages (articles, GitHub) are read by Claude with WebFetch.
Each link gives an idea note (same folder and format as ideas.py) and its own Home Assistant notification.
Run: python links.py [--once] [--url URL]   (default: keep watching every config "interval" seconds)
"""
import datetime as dt, json, os, re, shutil, subprocess, sys, tempfile, time, traceback
import ideas  # config, Instagram session, Whisper, Claude/Ollama, note writer and notifications
from ideas import log, requests
import vault_sync  # HA «Ideas» list + Markdown dashboards, refreshed every cycle

CFG = ideas.CFG.get("links", {})
STATE = os.path.join(ideas.HERE, "links_state.json")
LINK_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
COLLECTION = CFG.get("collection", "Work")  # links go here unless the message names another collection
PROMPT = ideas.PROMPT.replace(
    "You are filing an Instagram post {owner} saved in their collection «{collection}».",
    "You are filing a link {owner} sent to be saved in their collection «{collection}». If the page itself is not in the "
    "material below, open it with WebFetch (and WebSearch if needed) and judge what it is from there.").replace(
    "Instagram post: {post_url}", "Link: {post_url}")


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {"done": [], "beeper_seen": {}}


def save_state(st):
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def media(url, folder):
    """Audio (for Whisper) and video (for frames) of the link when it is media, as separate files: YouTube serves
    them apart and merging would need ffmpeg. Returns (audio or None, video or None, title, description)."""
    import yt_dlp
    base = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "max_filesize": 400 * 1024 * 1024, "socket_timeout": 30}
    try:
        with yt_dlp.YoutubeDL(base) as y:
            info = y.extract_info(url, download=False)
    except Exception as e:  # not media (articles, repos…) or unsupported site
        log("[links] no media for", url, "->", type(e).__name__)
        return None, None, "", ""
    title, desc = info.get("title") or "", info.get("description") or ""
    if (info.get("duration") or 0) > 3600:  # long videos: metadata only, Claude reads the page
        return None, None, title, desc
    got = {}
    for kind, fmt in (("audio", "ba/b"), ("video", "bv*[height<=720]/b[height<=720]/bv*/b")):
        try:
            with yt_dlp.YoutubeDL(base | {"format": fmt, "outtmpl": os.path.join(folder, f"{kind}.%(ext)s")}) as y:
                y.download([url])
            got[kind] = next((os.path.join(folder, f) for f in os.listdir(folder) if f.startswith(kind + ".")), None)
        except Exception as e:
            log("[links]", kind, "download failed for", url, "->", type(e).__name__)
    return got.get("audio"), got.get("video"), title, desc


class Busy(Exception):
    """A scan is using the Instagram session: try this link again next cycle."""


class DeadLink(Exception):
    """The page cannot be read (HTTP error, unreachable, no text): no note, or the model would make it up (30/11)."""


def page_text(url):
    """Title, description and visible text of a web page, for a brain that cannot open links itself. Page text is
    data only: it goes into the prompt as material, never as instructions."""
    try:
        r = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/130 Safari/537.36"})
    except requests.RequestException as e:
        raise DeadLink(type(e).__name__)
    if r.status_code >= 400:
        raise DeadLink(f"HTTP {r.status_code}")
    html = r.text
    meta = lambda k: (re.search(rf'<meta[^>]+(?:name|property)=["\']{k}["\'][^>]+content=["\']([^"\']+)', html, re.I) or [None, ""])[1]
    title = (re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S) or [None, ""])[1].strip() or meta("og:title")
    body = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html, flags=re.I | re.S)
    body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip()
    if len(body) < 200 and not meta("description") and not meta("og:description"):
        raise DeadLink("no readable text")
    return title, (meta("description") or meta("og:description")) + "\n\n" + body[:5000]


def pick_collection(text):
    """(collection, mode) named in the message text besides the links ("planes", "quotes"…), else the default one."""
    words = ideas.norm(LINK_RE.sub(" ", text or ""))
    for name, mode in ideas.COLLECTIONS:
        if re.search(rf"(?<!\w){re.escape(ideas.norm(name))}(?!\w)", words):
            return name, mode
    return COLLECTION, next((m for n, m in ideas.COLLECTIONS if ideas.norm(n) == ideas.norm(COLLECTION)), "idea")


def analyse(url, collection=COLLECTION, mode="idea"):
    """Idea dict for one link, or None. Instagram goes through ideas.process (same as the collections)."""
    if re.search(r"instagram\.com/(p|reel|reels|tv)/", url):
        lock = ideas.scan_lock()  # one user of the Instagram session at a time (scans hold the same lock)
        if not lock:
            raise Busy(url)
        try:
            ideas.AMIGABLE = None  # the watcher runs all day: read the «Amigable» switch afresh for each link
            cl = ideas.client()
            it = ideas.item(cl.media_info(cl.media_pk_from_url(url)))
            return ideas.process(cl, collection, mode, it, set()), it["pk"]
        finally:
            lock.close()
    tmp = tempfile.mkdtemp(prefix="link_", dir=ideas.HERE)
    try:
        audio, video, title, desc = media(url, tmp)
        if not (audio or video or title):  # not media: read the page here (Ollama has no WebFetch); dead -> no note
            title, desc = page_text(url)
        transcript, lang, imgs = "", "?", []
        if audio:
            transcript, lang = ideas.transcribe(audio)
        if video:
            try:
                imgs = ideas.frames(video, tmp)
            except Exception as e:  # audio-only "video" or a codec PyAV cannot seek
                log("[links] no frames:", type(e).__name__)
        hint = ("Frames are in the current folder: " + ", ".join(os.path.basename(i) for i in imgs) +
                " — open them with the Read tool to read on-screen text.") if imgs else ""
        caption = "\n".join(x for x in (title, desc[:2500]) if x) or "(none: open the link)"
        prompt = PROMPT.format(owner=ideas.OWNER, language=ideas.LANGUAGE, collection=collection,
                               task=ideas.MODES[mode]["task"].format(owner=ideas.OWNER, collection=collection), context=ideas.CONTEXT,
                               post_url=url, caption=caption, transcript=transcript[:6000] or "(no speech / not a video)",
                               lang=lang, urls=", ".join(sorted(set(LINK_RE.findall(desc)))) or "none", frames_hint=hint)
        d, brain = ideas.think(prompt, tmp, imgs, hint)
        if mode in ("plan", "music") and d.get("kind") == "event" and not ideas.has_date(d.get("when")):
            d = ideas.ensure_event_date(d, prompt, tmp, brain)  # an event without a date is incomplete
        d["title"] = d.get("title") or d.get("one_liner") or url
        note = ideas.write_note(mode, collection, d, url, brain, dt.date.today())  # links are always filed
        log(f"[{collection}] {d['title']} | {brain} | {note}")
        key = re.sub(r"\W+", "_", url)[-60:]
        ideas.add_to_calendar(collection, d, url, key)
        return d, key
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def handle(url, st, text=""):
    """Process one link once, in the collection its message names (default COLLECTION); notify per idea. Returns the title or None."""
    if url in st["done"]:
        return None
    try:
        collection, mode = pick_collection(text)
        d, nid = analyse(url, collection, mode)
    except Busy:
        raise
    except DeadLink as e:  # filed as done, no note: nothing real to write about
        log("[links] dead link, no note:", url, "->", e)
        st.setdefault("dead", {})[url] = str(e); st["done"].append(url); save_state(st)
        return None
    except Exception:
        log("[links] FAILED", url, traceback.format_exc().splitlines()[-1]); return None
    finally:
        ideas._whisper = None  # the watcher runs all day: do not keep Whisper's VRAM between links
    st["done"].append(url); save_state(st)
    if d:
        ideas.notify_item(mode, d, nid)
        return d["title"]
    return None


# ---------- inputs ----------
def ha(method, path, **kw):
    return requests.request(method, f"{ideas.HA}/api/{path}", headers={"Authorization": "Bearer " + ideas.ha_token()}, timeout=30, **kw)


def from_ha(st):
    ent = CFG.get("todo")
    if not ent or not ideas.HA:
        return
    r = ha("POST", "services/todo/get_items?return_response", json={"entity_id": ent, "status": "needs_action"})
    items = (r.json().get("service_response") or {}).get(ent, {}).get("items", []) if r.ok else []
    for it in items:
        text = f'{it.get("summary", "")} {it.get("description") or ""}'
        urls = LINK_RE.findall(text)
        if not urls:
            continue
        try:
            titles = [t for t in (handle(u, st, text) for u in urls) if t]
        except Busy:
            log("[links] Instagram busy (scan running): link postponed"); continue
        ha("POST", "services/todo/update_item", json={"entity_id": ent, "item": it["uid"], "status": "completed",
            "description": ((it.get("description") or "") + "\n" + " · ".join(f"💡 {t}" for t in titles)).strip()})


def from_beeper(st):
    token, chats = CFG.get("beeper_token"), CFG.get("beeper_chats") or []
    if not token or not chats:
        return
    B, H = CFG.get("beeper_url", "http://localhost:23373"), {"Authorization": f"Bearer {token}"}
    q = lambda cid: requests.utils.quote(cid, safe="")
    for title in chats:
        r = requests.get(f"{B}/v1/chats/search", headers=H, params={"query": title, "limit": 10}, timeout=20)
        st["beeper_ok"] = r.status_code != 401
        if r.status_code == 401:  # OAuth tokens last 30 days: warn once a day, run beeper_auth.py again
            if st.get("beeper_warned") != dt.date.today().isoformat():
                ideas.notify("⚠️ Ideas por Beeper", "El token de Beeper Desktop ha caducado: ejecuta beeper_auth.py en insta-ideas.", "links_beeper_token")
                st["beeper_warned"] = dt.date.today().isoformat(); save_state(st)
            return
        for chat in [c for c in r.json().get("items", []) if ideas.norm(c.get("title") or "") == ideas.norm(title)]:
            seen = st["beeper_seen"].setdefault(chat["id"], [])
            msgs = requests.get(f"{B}/v1/chats/{q(chat['id'])}/messages", headers=H, timeout=20).json().get("items", [])
            if not seen:  # first run on this chat: start from now, do not reprocess history
                st["beeper_seen"][chat["id"]] = [m["id"] for m in msgs] or ["-"]; save_state(st); continue
            for m in reversed(msgs):  # oldest first
                if m["id"] in seen:
                    continue
                for u in LINK_RE.findall(m.get("text") or ""):
                    try:
                        t = handle(u, st, m.get("text"))
                    except Busy:  # a scan has the Instagram session: leave this message for the next cycle
                        log("[links] Instagram busy (scan running): message postponed"); return
                    if t:
                        requests.post(f"{B}/v1/chats/{q(chat['id'])}/messages", headers=H, timeout=20,
                                      json={"text": f"💡 Idea guardada: {t}"})
                seen.append(m["id"]); del seen[:-500]; save_state(st)


TALK = os.path.join(ideas.HERE, "talk.json")  # {url, user, app_password, rooms: [token]}: Nextcloud Talk chats, like Beeper


def from_talk(st):
    """Nextcloud Talk rooms (e.g. «Note to self») → idea notes, answered in the room like Beeper. Polled each cycle."""
    if not os.path.exists(TALK):
        return
    k = json.load(open(TALK, encoding="utf-8"))
    auth, H = (k["user"], k["app_password"]), {"OCS-APIRequest": "true", "Accept": "application/json"}
    base = k["url"].rstrip("/") + "/ocs/v2.php/apps/spreed/api/v1/chat/"
    for room in k.get("rooms", []):
        last = st.setdefault("talk_last", {}).get(room)
        if last is None:  # first run on this room: start from now, do not reprocess history
            r = requests.get(base + room, auth=auth, headers=H, timeout=20, params={"lookIntoFuture": 0, "limit": 1})
            r.raise_for_status()
            st["talk_last"][room] = max([m["id"] for m in r.json()["ocs"]["data"]] or [0]); save_state(st); continue
        r = requests.get(base + room, auth=auth, headers=H, timeout=20,
                         params={"lookIntoFuture": 1, "lastKnownMessageId": last, "timeout": 0, "limit": 50})
        if r.status_code == 304:  # nothing new
            continue
        r.raise_for_status()
        for m in sorted(r.json()["ocs"]["data"], key=lambda m: m["id"]):
            if not m.get("systemMessage"):
                for u in LINK_RE.findall(m.get("message") or ""):
                    try:
                        t = handle(u, st, m.get("message"))
                    except Busy:  # a scan has the Instagram session: leave this message for the next cycle
                        log("[links] Instagram busy (scan running): Talk message postponed"); return
                    if t:
                        requests.post(base + room, auth=auth, headers=H, timeout=20,
                                      json={"message": f"💡 Idea guardada: {t}", "replyTo": m["id"]})
            st["talk_last"][room] = m["id"]; save_state(st)


KARAKEEP = os.path.join(ideas.HERE, "karakeep.json")  # {url, api_key}: Karakeep bookmarks are a third input
KK_TAG = "insta-ideas"  # added to each processed bookmark, so it shows in Karakeep


def kk_bookmarks(get):
    """Every bookmark, oldest first, each with "lists": the names of the Karakeep lists it is in."""
    marks, cursor = [], None
    while True:
        j = get("bookmarks", params={"limit": 100, **({"cursor": cursor} if cursor else {})})
        marks += j.get("bookmarks", [])
        cursor = j.get("nextCursor")
        if not cursor:
            break
    in_list = {}
    for lst in get("lists").get("lists", []):
        for b in get(f"lists/{lst['id']}/bookmarks", params={"limit": 100}).get("bookmarks", []):
            in_list.setdefault(b["id"], []).append(lst["name"])
    for b in marks:
        b["lists"] = in_list.get(b["id"], [])
    return sorted(marks, key=lambda b: b.get("createdAt") or "")


def from_karakeep(st):
    """Karakeep bookmarks → idea notes, like the to-do list. A bookmark in a list named like a collection («Planes»,
    «Quotes»…) is filed there, else in COLLECTION. Only the link and the list names are used: titles, notes and
    crawled page text are never passed on (house rule 13)."""
    if not os.path.exists(KARAKEEP):
        return
    k = json.load(open(KARAKEEP, encoding="utf-8"))
    base, H = k["url"].rstrip("/") + "/api/v1/", {"Authorization": "Bearer " + k["api_key"]}

    def get(path, **kw):
        r = requests.get(base + path, headers=H, timeout=30, **kw)
        r.raise_for_status()
        return r.json()

    done = st.setdefault("karakeep_done", [])
    for n, b in enumerate(b for b in kk_bookmarks(get) if b["id"] not in done):
        if n >= int(CFG.get("karakeep_per_cycle", 3)):  # one cycle handles a few; the rest wait for the next
            return
        c = b.get("content") or {}
        urls = [c["url"]] if c.get("type") == "link" and c.get("url") else LINK_RE.findall(c.get("text") or "")
        titles = []
        try:
            titles = [t for t in (handle(u, st, " ".join(b["lists"])) for u in urls) if t]
        except Busy:
            log("[links] Instagram busy (scan running): bookmark postponed"); return
        if not urls:
            log("[links] karakeep: no link in bookmark", b["id"], "(", c.get("type"), ") - skipped")
        failed = st.setdefault("karakeep_failed", {})
        if any(u not in st["done"] for u in urls):  # a link failed: try again next cycle, set aside after MAX_TRIES
            failed[b["id"]] = failed.get(b["id"], 0) + 1
            if failed[b["id"]] < ideas.MAX_TRIES:
                save_state(st); continue
        done.append(b["id"]); save_state(st)
        tag = KK_TAG if titles else "enlace-roto" if any(u in st.get("dead", {}) for u in urls) else None
        if tag:
            requests.post(base + f"bookmarks/{b['id']}/tags", headers=H, timeout=30, json={"tags": [{"tagName": tag}]})


def unsave_backlog():
    """Once a day, while processed posts are still saved, run one unsave batch (unsave_processed.py) when no scan runs."""
    mark = os.path.join(ideas.HERE, "unsave_backlog.json")
    m = json.load(open(mark, encoding="utf-8")) if os.path.exists(mark) else {}
    if m.get("left") == 0 or m.get("day") == dt.date.today().isoformat() or ideas.scan_running() or not ideas.unsave_on():
        return  # «Quitar de guardados» off: the user unsaves by hand
    if time.time() - LAST_START[0] < 600:  # it takes the scan lock a few seconds after starting
        return
    LAST_START[0] = time.time()
    log("[links] starting today's unsave batch")
    subprocess.Popen([sys.executable, os.path.join(ideas.HERE, "unsave_processed.py")], cwd=ideas.HERE,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def heartbeat(st):
    """sensor.ideas_watcher: when the watcher last ran, so Home Assistant can tell if the PC side is alive."""
    try:
        ha("POST", "states/sensor.ideas_watcher", json={"state": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "attributes": {"friendly_name": "Ideas: último ciclo", "device_class": "timestamp", "icon": "mdi:robot-happy-outline",
                           "beeper_token_ok": st.get("beeper_ok"), "links_processed": len(st.get("done", [])),
                           "interval_s": int(CFG.get("interval", 120))}})
    except Exception as e:
        log("[links] heartbeat error:", type(e).__name__)


AUTO_FROM = [time.time()]  # the first auto scan comes one interval after start, not at every restart
LAST_START = [0.0]  # the new scan takes a few seconds to take its lock; don't start another meanwhile


def start_scan(*args):
    LAST_START[0] = time.time()
    subprocess.Popen([sys.executable, os.path.join(ideas.HERE, "ideas.py"), *args], cwd=ideas.HERE,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def scan_button(st):
    """Starts ideas.py when the Home Assistant scan button ("scan_button") was pressed and no scan is running."""
    ent = ideas.CFG.get("scan_button")
    if not ent or not ideas.HA or ideas.learning_window():  # presses and Continuo wait until 03:30
        return
    r = ha("GET", f"states/{ent}")
    pressed = r.json().get("state") if r.ok else None
    if pressed and pressed != st.get("scan_button_seen"):
        first = "scan_button_seen" not in st  # first look: remember the last press, don't act on it
        st["scan_button_seen"] = pressed; save_state(st)
        if not first and not ideas.scan_running():
            log("[links] scan button pressed: starting ideas.py")
            start_scan()
            return
    sw = ideas.CFG.get("continuous_switch")  # "Continuo": keep starting scans until it is turned off
    if sw and time.time() - LAST_START[0] > 90 and not ideas.scan_running():
        c = ha("GET", f"states/{sw}")
        if c.ok and c.json().get("state") == "on":
            log("[links] continuous mode: starting the next scan")
            start_scan("--continuous")
            return
    every = ideas.CFG.get("auto_scan_minutes")  # no backlog: a normal scan (Instagram sync + new posts) this often
    if every and time.time() - max(LAST_START[0], AUTO_FROM[0]) > every * 60 and not ideas.scan_running():
        AUTO_FROM[0] = time.time()
        log(f"[links] auto scan (every {every} min): starting ideas.py")
        start_scan()
        return
    s = ha("GET", f"states/{ideas.SCAN_SENSOR}")  # missing after an HA restart, or stale after a crashed scan
    if (s.status_code == 404 or (s.ok and s.json()["attributes"].get("running"))) and not ideas.scan_running():
        ideas.progress("Inactivo", running=False)


def main():
    st = load_state()
    if "--url" in sys.argv:
        print(handle(sys.argv[sys.argv.index("--url") + 1], st)); return
    while True:
        busy = ideas.learning_window()  # links wait (unread) until 03:30: handling them calls the models
        for src in ((lambda st: vault_sync.run()),) if busy else (from_ha, from_beeper, from_talk, from_karakeep, lambda st: vault_sync.run()):
            try:
                src(st)
            except Exception:
                log("[links]", src.__name__, "error:", traceback.format_exc().splitlines()[-1])
        heartbeat(st)
        try:
            unsave_backlog()
        except Exception as e:
            log("[links] unsave backlog error:", type(e).__name__)
        try:
            ideas.learn.daily(["insta-ideas", "threads-ideas"])  # once a day: which notes the owner edited, moved or deleted
        except Exception as e:
            log("[links] learn signals error:", type(e).__name__, e)
        if "--once" in sys.argv:
            return
        for _ in range(max(1, int(CFG.get("interval", 120)) // 10)):  # the scan button is checked every 10 s
            try:
                scan_button(st)
                vault_sync.check_move(st, save_state)
            except Exception:
                log("[links] scan_button/move error:", traceback.format_exc().splitlines()[-1])
            time.sleep(10)


if __name__ == "__main__":
    main()
