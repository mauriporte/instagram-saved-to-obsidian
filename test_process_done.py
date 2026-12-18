import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import ideas

IT = {"pk": "1", "code": "ABC", "type": 2, "caption": "hi"}


def _stub(monkeypatch, d, note_error=None):
    monkeypatch.setattr(ideas, "download", lambda cl, it, tmp: [])
    monkeypatch.setattr(ideas, "post_prompt", lambda *a, **k: "p")
    monkeypatch.setattr(ideas, "think", lambda *a, **k: (dict(d), "ollama"))
    monkeypatch.setattr(ideas, "add_to_calendar", lambda *a, **k: None)
    monkeypatch.setattr(ideas, "log", lambda *a, **k: None)

    def write_note(*a, **k):
        if note_error:
            raise note_error
        return "note.md"
    monkeypatch.setattr(ideas, "write_note", write_note)


def _mode():
    return next(m for m, v in ideas.MODES.items() if v.get("skip_irrelevant")
                and m not in ("plan", "music", "odd") and m not in ideas.PICTURE_MODES)


def test_note_crash_is_not_marked_done(monkeypatch):
    _stub(monkeypatch, {"title": "t", "relevant": True}, AttributeError("'dict' object has no attribute 'strip'"))
    done = set()
    assert ideas.process(None, "Work", _mode(), IT, done) is None
    assert "1" not in done  # counted as failed by scan() and retried


def test_written_note_is_done(monkeypatch):
    _stub(monkeypatch, {"title": "t", "relevant": True})
    done = set()
    assert ideas.process(None, "Work", _mode(), IT, done)
    assert "1" in done


def test_not_relevant_is_done(monkeypatch):
    _stub(monkeypatch, {"title": "t", "relevant": False})
    done = set()
    assert ideas.process(None, "Work", _mode(), IT, done) is None
    assert "1" in done
