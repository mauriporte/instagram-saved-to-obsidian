"""links.handle hands 9B mode back after every link (success, failure, Busy), so voice isn't down for 2 h."""
import sys, types, pytest

sys.argv = ["test"]
import links, ideas


@pytest.fixture
def calls(monkeypatch):
    c = []
    monkeypatch.setattr(ideas, "nine_end", lambda: c.append("off"))
    monkeypatch.setattr(links, "save_state", lambda st: None)
    monkeypatch.setattr(links, "pick_collection", lambda t: ("Work", "idea"))
    monkeypatch.setattr(ideas, "notify_item", lambda *a: None)
    return c


def test_success_releases(calls, monkeypatch):
    monkeypatch.setattr(links, "analyse", lambda u, c, m: ({"title": "T"}, "k"))
    assert links.handle("https://x/1", {"done": []}) == "T" and calls == ["off"]


def test_failure_releases(calls, monkeypatch):
    def boom(*a): raise RuntimeError("x")
    monkeypatch.setattr(links, "analyse", boom)
    assert links.handle("https://x/2", {"done": []}) is None and calls == ["off"]


def test_busy_releases_and_reraises(calls, monkeypatch):
    def busy(*a): raise links.Busy("u")
    monkeypatch.setattr(links, "analyse", busy)
    with pytest.raises(links.Busy):
        links.handle("https://x/3", {"done": []})
    assert calls == ["off"]


def test_done_link_skips(calls):
    assert links.handle("https://x/4", {"done": ["https://x/4"]}) is None and calls == []
