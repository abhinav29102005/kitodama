"""Shared persistent SQLite + FTS5 + Markdown Hive Mind store."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

DEFAULT_HIVEMIND_DIR = Path.home() / ".gemini" / "antigravity" / "hivemind"


def _utc_now_iso() -> str:
    return datetime.now(tz=UTC).isoformat()


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", text.strip()).strip("-").lower()
    return cleaned[:48] or "entry"


class MemoryEntry(BaseModel):
    """A single knowledge, dictation, or screen-capture entry in the Hive Mind."""

    id: str
    kind: str
    title: str
    content: str
    tags: list[str] = Field(default_factory=list)
    image_path: str | None = None
    source: str = "hitodama"
    created_at: str


class TodoItem(BaseModel):
    """A task stored in the shared Hive Mind."""

    id: str
    title: str
    due_iso: str | None = None
    done: bool = False
    created_at: str
    completed_at: str | None = None


class RoutineItem(BaseModel):
    """A scheduled command, app launch, or web search routine."""

    id: str
    name: str
    schedule_spec: str
    action_type: str
    target: str
    enabled: bool = True
    last_run_at: str | None = None
    created_at: str


class HiveMindStore:
    """Thread/process-safe WAL SQLite + FTS5 + Markdown mirror store."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = Path(base_dir) if base_dir is not None else DEFAULT_HIVEMIND_DIR
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.captures_dir = self.base_dir / "captures"
        self.notes_dir = self.base_dir / "notes"
        self.cli_workspace_dir = self.base_dir / "cli_workspace"
        self.captures_dir.mkdir(parents=True, exist_ok=True)
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        self.cli_workspace_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.base_dir / "hivemind.db"
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    image_path TEXT,
                    source TEXT NOT NULL DEFAULT 'hitodama',
                    created_at TEXT NOT NULL
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    id UNINDEXED,
                    kind,
                    title,
                    content,
                    tags_json,
                    content='memories',
                    content_rowid='rowid'
                );

                CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                    INSERT INTO memories_fts(rowid, id, kind, title, content, tags_json)
                    VALUES (new.rowid, new.id, new.kind, new.title, new.content, new.tags_json);
                END;

                CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                    INSERT INTO memories_fts(
                        memories_fts, rowid, id, kind, title, content, tags_json
                    )
                    VALUES (
                        'delete', old.rowid, old.id, old.kind, old.title, old.content, old.tags_json
                    );
                END;

                CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
                    INSERT INTO memories_fts(
                        memories_fts, rowid, id, kind, title, content, tags_json
                    )
                    VALUES (
                        'delete', old.rowid, old.id, old.kind, old.title, old.content, old.tags_json
                    );
                    INSERT INTO memories_fts(rowid, id, kind, title, content, tags_json)
                    VALUES (new.rowid, new.id, new.kind, new.title, new.content, new.tags_json);
                END;

                CREATE TABLE IF NOT EXISTS todos (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    due_iso TEXT,
                    done INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    completed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS routines (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    schedule_spec TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    target TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_run_at TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )

    def save_memory(
        self,
        kind: str,
        title: str,
        content: str,
        tags: list[str] | None = None,
        image_path: str | None = None,
        source: str = "hitodama",
    ) -> MemoryEntry:
        """Persist a capture, dictation, or knowledge entry and mirror it to Markdown."""
        entry = MemoryEntry(
            id=str(uuid.uuid4()),
            kind=kind.strip() or "note",
            title=title.strip() or "Untitled",
            content=content.strip(),
            tags=list(tags or []),
            image_path=image_path,
            source=source,
            created_at=_utc_now_iso(),
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memories (
                    id, kind, title, content, tags_json, image_path, source, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.id,
                    entry.kind,
                    entry.title,
                    entry.content,
                    json.dumps(entry.tags),
                    entry.image_path,
                    entry.source,
                    entry.created_at,
                ),
            )
        self._write_markdown_mirror(entry)
        return entry

    def _write_markdown_mirror(self, entry: MemoryEntry) -> Path:
        folder = self.captures_dir if entry.kind == "capture" else self.notes_dir
        stamp = entry.created_at[:19].replace(":", "-")
        md_path = folder / f"{stamp}_{_slugify(entry.title)}_{entry.id[:8]}.md"
        lines = [
            f"# {entry.title}",
            "",
            f"- **ID:** `{entry.id}`",
            f"- **Kind:** `{entry.kind}`",
            f"- **Source:** `{entry.source}`",
            f"- **Created:** `{entry.created_at}`",
            f"- **Tags:** {', '.join(entry.tags) if entry.tags else 'none'}",
        ]
        if entry.image_path:
            lines.append(f"- **Image:** `{entry.image_path}`")
        lines.extend(["", "## Content", "", entry.content, ""])
        md_path.write_text("\n".join(lines), encoding="utf-8")
        return md_path

    def search_memory(
        self,
        query: str,
        kind: str | None = None,
        limit: int = 10,
    ) -> list[MemoryEntry]:
        """Search memories using FTS5 with a LIKE fallback for punctuation queries."""
        capped = max(1, min(limit, 50))
        cleaned = query.strip()
        if not cleaned:
            return self.recent_memories(kind=kind, limit=capped)

        tokens = re.findall(r"[A-Za-z0-9_]+", cleaned)
        with self._connect() as conn:
            rows: list[sqlite3.Row] = []
            if tokens:
                fts_query = " OR ".join(f'"{t}"*' for t in tokens)
                sql = (
                    "SELECT m.* FROM memories_fts f "
                    "JOIN memories m ON m.rowid = f.rowid "
                    "WHERE memories_fts MATCH ? "
                )
                params: list[object] = [fts_query]
                if kind:
                    sql += "AND m.kind = ? "
                    params.append(kind)
                sql += "ORDER BY bm25(memories_fts), m.created_at DESC LIMIT ?"
                params.append(capped)
                rows = conn.execute(sql, params).fetchall()

            if not rows:
                like = f"%{cleaned}%"
                sql = (
                    "SELECT * FROM memories "
                    "WHERE (title LIKE ? OR content LIKE ? OR tags_json LIKE ?) "
                )
                params = [like, like, like]
                if kind:
                    sql += "AND kind = ? "
                    params.append(kind)
                sql += "ORDER BY created_at DESC LIMIT ?"
                params.append(capped)
                rows = conn.execute(sql, params).fetchall()

        return [self._row_to_memory(r) for r in rows]

    def recent_memories(self, kind: str | None = None, limit: int = 10) -> list[MemoryEntry]:
        """Return most recent memories, optionally filtered by kind."""
        capped = max(1, min(limit, 50))
        with self._connect() as conn:
            if kind:
                rows = conn.execute(
                    "SELECT * FROM memories WHERE kind = ? ORDER BY created_at DESC LIMIT ?",
                    (kind, capped),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memories ORDER BY created_at DESC LIMIT ?",
                    (capped,),
                ).fetchall()
        return [self._row_to_memory(r) for r in rows]

    @staticmethod
    def _row_to_memory(row: sqlite3.Row) -> MemoryEntry:
        return MemoryEntry(
            id=str(row["id"]),
            kind=str(row["kind"]),
            title=str(row["title"]),
            content=str(row["content"]),
            tags=list(json.loads(str(row["tags_json"]))),
            image_path=str(row["image_path"]) if row["image_path"] is not None else None,
            source=str(row["source"]),
            created_at=str(row["created_at"]),
        )

    def add_todo(self, title: str, due_iso: str | None = None) -> TodoItem:
        """Create a new persistent to-do item."""
        item = TodoItem(
            id=str(uuid.uuid4())[:8],
            title=title.strip(),
            due_iso=due_iso.strip() if due_iso else None,
            done=False,
            created_at=_utc_now_iso(),
            completed_at=None,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO todos (id, title, due_iso, done, created_at, completed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item.id, item.title, item.due_iso, 0, item.created_at, None),
            )
        return item

    def list_todos(self, include_done: bool = False) -> list[TodoItem]:
        """List to-dos ordered by completion and creation time."""
        with self._connect() as conn:
            if include_done:
                rows = conn.execute(
                    "SELECT * FROM todos ORDER BY done ASC, created_at DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM todos WHERE done = 0 ORDER BY created_at DESC"
                ).fetchall()
        return [
            TodoItem(
                id=str(r["id"]),
                title=str(r["title"]),
                due_iso=str(r["due_iso"]) if r["due_iso"] is not None else None,
                done=bool(r["done"]),
                created_at=str(r["created_at"]),
                completed_at=str(r["completed_at"]) if r["completed_at"] is not None else None,
            )
            for r in rows
        ]

    def complete_todo(self, todo_id: str) -> TodoItem | None:
        """Mark a to-do completed by ID or ID prefix."""
        now = _utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM todos WHERE id = ? OR id LIKE ?",
                (todo_id, f"{todo_id}%"),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE todos SET done = 1, completed_at = ? WHERE id = ?",
                (now, row["id"]),
            )
            updated = conn.execute("SELECT * FROM todos WHERE id = ?", (row["id"],)).fetchone()
        if updated is None:
            return None
        return TodoItem(
            id=str(updated["id"]),
            title=str(updated["title"]),
            due_iso=str(updated["due_iso"]) if updated["due_iso"] is not None else None,
            done=bool(updated["done"]),
            created_at=str(updated["created_at"]),
            completed_at=str(updated["completed_at"]) if updated["completed_at"] else None,
        )

    def add_routine(
        self,
        name: str,
        schedule_spec: str,
        action_type: str,
        target: str,
    ) -> RoutineItem:
        """Persist a scheduled routine (e.g. '09:00' daily or ISO datetime)."""
        item = RoutineItem(
            id=str(uuid.uuid4())[:8],
            name=name.strip(),
            schedule_spec=schedule_spec.strip(),
            action_type=action_type.strip().lower(),
            target=target.strip(),
            enabled=True,
            last_run_at=None,
            created_at=_utc_now_iso(),
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO routines (
                    id, name, schedule_spec, action_type, target, enabled, last_run_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.id,
                    item.name,
                    item.schedule_spec,
                    item.action_type,
                    item.target,
                    1,
                    None,
                    item.created_at,
                ),
            )
        return item

    def list_routines(self, enabled_only: bool = True) -> list[RoutineItem]:
        """Return configured routines."""
        with self._connect() as conn:
            if enabled_only:
                rows = conn.execute(
                    "SELECT * FROM routines WHERE enabled = 1 ORDER BY created_at DESC"
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM routines ORDER BY created_at DESC").fetchall()
        return [
            RoutineItem(
                id=str(r["id"]),
                name=str(r["name"]),
                schedule_spec=str(r["schedule_spec"]),
                action_type=str(r["action_type"]),
                target=str(r["target"]),
                enabled=bool(r["enabled"]),
                last_run_at=str(r["last_run_at"]) if r["last_run_at"] is not None else None,
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    def mark_routine_ran(self, routine_id: str) -> None:
        """Record the timestamp when a routine last executed."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE routines SET last_run_at = ? WHERE id = ?",
                (_utc_now_iso(), routine_id),
            )

    def delete_routine(self, routine_id: str) -> bool:
        """Delete a routine by ID."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM routines WHERE id = ?", (routine_id,))
            return cur.rowcount > 0
