"""Karakeep input of links.py, with Karakeep and handle() faked: python test_karakeep.py"""
import os, tempfile
import links

MARKS = [{"id": "b2", "createdAt": "2026-11-30T02:00:00Z", "content": {"type": "link", "url": "https://two.example/"}},
         {"id": "b1", "createdAt": "2026-11-30T01:00:00Z", "content": {"type": "link", "url": "https://one.example/"}},
         {"id": "b3", "createdAt": "2026-11-30T03:00:00Z", "content": {"type": "asset"}},
         {"id": "b4", "createdAt": "2026-11-30T04:00:00Z", "content": {"type": "link", "url": "https://bad.example/"}}]


class R:
    def __init__(self, j): self.j = j
    def raise_for_status(self): pass
    def json(self): return self.j


def fake_get(url, **kw):
    path = url.split("/api/v1/")[1]
    return R({"bookmarks": [{"id": "b1"}]} if path.startswith("lists/") else {"lists": [{"id": "L", "name": "Planes"}]}
             if path == "lists" else {"bookmarks": MARKS, "nextCursor": None})


calls, tags = [], []
links.requests.get = fake_get
links.requests.post = lambda url, **kw: tags.append(url.split("bookmarks/")[1])
links.save_state = lambda st: None


def fake_handle(u, st, text=""):
    calls.append((u, text))
    if "bad" in u:
        return None  # failed: not added to done
    st["done"].append(u)
    return "T " + u


links.handle = fake_handle
links.KARAKEEP = os.path.join(tempfile.mkdtemp(), "karakeep.json")
open(links.KARAKEEP, "w").write('{"url": "http://kk", "api_key": "x"}')
links.CFG["karakeep_per_cycle"] = 10
st = {"done": []}
links.from_karakeep(st)
assert calls[0] == ("https://one.example/", "Planes"), calls  # oldest first, list name picks the collection
assert calls[1] == ("https://two.example/", ""), calls
assert st["karakeep_done"] == ["b1", "b2", "b3"], st          # the asset has no link: skipped, done
assert st["karakeep_failed"] == {"b4": 1} and tags == ["b1/tags", "b2/tags"], (st, tags)
links.from_karakeep(st); links.from_karakeep(st)                # the failing one gives up after MAX_TRIES
assert "b4" in st["karakeep_done"] and len(calls) == 5, (st, calls)
links.from_karakeep(st)
assert len(calls) == 5                                          # nothing left: no more calls
print("karakeep ok")

# dead links: no note, done, tagged «enlace-roto» in Karakeep
class P:
    def __init__(self, code, text=""): self.status_code, self.text = code, text
links.requests.get = lambda url, **kw: P(404)
try:
    links.page_text("https://gone.example/"); raise AssertionError("404 must be a DeadLink")
except links.DeadLink as e:
    assert str(e) == "HTTP 404"
links.requests.get = lambda url, **kw: P(200, "<html><head><title>Hi</title><script>x()</script></head><body></body></html>")
try:
    links.page_text("https://empty.example/"); raise AssertionError("empty page must be a DeadLink")
except links.DeadLink as e:
    assert str(e) == "no readable text"
links.requests.get = lambda url, **kw: P(200, "<title>Real</title><meta name=\"description\" content=\"About it\"><p>" + "word " * 60 + "</p>")
t, d = links.page_text("https://ok.example/")
assert t == "Real" and d.startswith("About it") and "word" in d, (t, d[:40])

import importlib
real = importlib.reload(links)  # the real handle(), with analyse() raising DeadLink
real.save_state = lambda st: None
real.analyse = lambda url, c, m: (_ for _ in ()).throw(real.DeadLink("HTTP 404"))
st = {"done": []}
assert real.handle("https://gone.example/", st) is None
assert st["done"] == ["https://gone.example/"] and st["dead"] == {"https://gone.example/": "HTTP 404"}
print("dead links ok")
