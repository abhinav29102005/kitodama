"""Tests for the shared Hive Mind SQLite FTS5 + Markdown store."""

from __future__ import annotations

from pathlib import Path

from hitodama_agy.hivemind import HiveMindStore


def test_save_and_search_memory(tmp_path: Path) -> None:
    store = HiveMindStore(base_dir=tmp_path)
    entry = store.save_memory(
        kind="capture",
        title="TypeScript Error Fix",
        content="Resolved TS2322 by narrowing union type before return.",
        tags=["typescript", "bug"],
        source="hitodama-agy",
    )
    assert entry.id
    hits = store.search_memory("TS2322")
    assert len(hits) == 1
    assert hits[0].title == "TypeScript Error Fix"

    md_files = list((tmp_path / "captures").glob("*.md"))
    assert len(md_files) == 1
    assert "TS2322" in md_files[0].read_text(encoding="utf-8")


def test_todos_and_routines_lifecycle(tmp_path: Path) -> None:
    store = HiveMindStore(base_dir=tmp_path)
    t1 = store.add_todo("Call Mom", due_iso="18:00")
    t2 = store.add_todo("Review PR")

    open_items = store.list_todos(include_done=False)
    assert {i.id for i in open_items} == {t1.id, t2.id}

    done = store.complete_todo(t1.id[:4])
    assert done is not None and done.done is True
    assert [i.id for i in store.list_todos(include_done=False)] == [t2.id]

    r = store.add_routine("Morning Apps", "09:00", "app", "vscode")
    assert [x.id for x in store.list_routines()] == [r.id]
    store.mark_routine_ran(r.id)
    assert store.list_routines()[0].last_run_at is not None
    assert store.delete_routine(r.id) is True
    assert store.list_routines() == []
