"""from_talk: first run starts from now; later runs process each new link once and reply in the room."""
import json, os, tempfile
import links


class R:
    def __init__(self, code, data=None):
        self.status_code, self._d = code, data

    def json(self):
        return {"ocs": {"data": self._d}}

    def raise_for_status(self):
        assert self.status_code < 400


def test_from_talk(monkeypatch):
    cfg = os.path.join(tempfile.mkdtemp(), "talk.json")
    json.dump({"url": "http://nc", "user": "u", "app_password": "p", "rooms": ["room1"]}, open(cfg, "w"))
    monkeypatch.setattr(links, "TALK", cfg)
    monkeypatch.setattr(links, "save_state", lambda st: None)
    monkeypatch.setattr(links, "handle", lambda u, st, text="": "Título")
    posts, gets = [], []
    monkeypatch.setattr(links.requests, "post", lambda url, **kw: posts.append(kw["json"]))
    st = {"done": []}

    monkeypatch.setattr(links.requests, "get", lambda url, **kw: gets.append(kw["params"]) or R(200, [{"id": 7}]))
    links.from_talk(st)
    assert st["talk_last"]["room1"] == 7 and not posts  # history is not reprocessed

    new = [{"id": 9, "message": "mira https://example.com/a", "systemMessage": ""},
           {"id": 8, "message": "sin enlace", "systemMessage": ""}]
    monkeypatch.setattr(links.requests, "get", lambda url, **kw: gets.append(kw["params"]) or R(200, new))
    links.from_talk(st)
    assert gets[-1]["lastKnownMessageId"] == 7
    assert st["talk_last"]["room1"] == 9 and posts == [{"message": "💡 Idea guardada: Título", "replyTo": 9}]

    monkeypatch.setattr(links.requests, "get", lambda url, **kw: R(304))
    links.from_talk(st)
    assert st["talk_last"]["room1"] == 9 and len(posts) == 1
