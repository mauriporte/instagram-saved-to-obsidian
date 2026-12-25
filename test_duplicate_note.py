import datetime, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import ideas

LIST_NOTE = ('---\ntype: "idea"\nurl: "https://github.com/mattpocock/skills"\nsource: "https://www.instagram.com/p/X1/"\n---\n'
             '# 5 repos de tooling para agentes de código\n\n- **Enlace:** https://github.com/mattpocock/skills\n\n'
             '## Qué es\nCarrusel con 5 repos: mattpocock/skills, humanizer, ECC, ponytail y VoiceStudio.\n\n---\nVolver a [[Ideas]] · [[Home]]\n')


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(ideas, "BASE", str(tmp_path))
    monkeypatch.setattr(ideas, "log", lambda *a, **k: None)
    monkeypatch.setattr(ideas.learn, "record", lambda *a, **k: None)
    monkeypatch.setattr(ideas, "body_for", lambda *a, **k: "body\n")
    folder = tmp_path / ideas.MODES["idea"]["folder"]
    folder.mkdir(parents=True)
    return folder


def test_list_note_and_single_repo_note_both_kept_and_linked(tmp_path, monkeypatch):
    folder = _setup(tmp_path, monkeypatch)
    old = folder / "2026-10-19 5 repos de tooling para agentes de código.md"
    old.write_text(LIST_NOTE, encoding="utf-8")
    d = {"title": "Skills de Matt Pocock", "url": "https://github.com/MattPocock/skills/", "one_liner": ""}
    name = ideas.write_note("idea", "Work", d, "https://www.threads.com/@u/post/Y", "x", datetime.date(2026, 12, 25))
    new = folder / name
    assert new != old and new.exists() and len(list(folder.glob("*.md"))) == 2
    assert "VoiceStudio" in old.read_text(encoding="utf-8")  # the list note keeps all its content
    assert f"[[{old.stem}]]" in new.read_text(encoding="utf-8")
    assert f"[[{new.stem}]]" in old.read_text(encoding="utf-8") and old.read_text(encoding="utf-8").rstrip().endswith("[[Home]]")
    # the same post processed again rewrites its own note and links nothing new
    assert ideas.write_note("idea", "Work", d, "https://www.threads.com/@u/post/Y", "x", datetime.date(2026, 12, 25)) == name
    assert old.read_text(encoding="utf-8").count("Posible duplicado") == 1


def test_link_key():
    k = ideas.link_key
    assert k("https://www.barcelonaturisme.com") is None and k("https://palaumusica.cat/") is None  # no path: never a key
    assert k("https://github.com/mattpocock") is None  # GitHub needs owner/repo
    assert k("https://www.threads.com/@u/post/Y") is None and k("https://www.instagram.com/p/X/") is None
    assert k("https://youtube.com/watch?v=7xTGNNLPyMI") != k("https://youtube.com/watch?v=other")  # query kept
    assert k("https://github.com/a/b.git?utm_source=x") == k("https://github.com/A/b/")  # tracking dropped
