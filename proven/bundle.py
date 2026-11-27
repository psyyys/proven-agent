"""Build a classified session manifest and a portable delivery bundle.

The bundle is derived from the live session and its append-only trace. It does not move or mutate the
working database; it simply presents the same evidence in a folder structure that is easy to review.
"""

from __future__ import annotations

import io
import json
import time
import zipfile
from pathlib import Path
from typing import Any

from . import trace as T
from .agent import Session
from .changes import changes_to_markdown, derive_changes
from .notebook import export_notebook
from .trace import TraceStore
from .trace_export import run_to_markdown

CATEGORIES = ("inputs", "context", "changes", "artifacts", "logs")


def _jsonl(rows: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in rows)


def _table_source(session: Session, meta: dict[str, Any]) -> Path | None:
    filename = str(meta.get("file") or "")
    dataset_id = meta.get("dataset")
    if dataset_id:
        dataset = session.pack.dataset(dataset_id)
        if dataset:
            for rel in dataset.files:
                if Path(rel).name == filename:
                    return session.settings.data_dir / rel
    # Backward compatibility for sessions created before table metadata stored the dataset id.
    for dataset in session.pack.datasets:
        for rel in dataset.files:
            if Path(rel).name == filename:
                return session.settings.data_dir / rel
    candidate = session.files_dir / filename
    return candidate if candidate.exists() else None


def build_manifest(session: Session, trace: TraceStore, *, include_content: bool = True) -> tuple[dict[str, Any], dict[str, bytes]]:
    files: dict[str, bytes] = {}
    entries: list[dict[str, Any]] = []

    def add(category: str, path: str, data: str | bytes | None, *, run_id: str | None = None, kind: str = "text",
            size: int | None = None) -> None:
        if data is None:
            raw = b""
            actual_size = size or 0
        else:
            raw = data.encode("utf-8") if isinstance(data, str) else data
            actual_size = len(raw)
            if include_content:
                files[path] = raw
        entries.append({"path": path, "category": category, "size": actual_size, "run_id": run_id, "kind": kind})

    # Inputs: actual source files used by the session.
    for meta in session.tables.values():
        source = _table_source(session, meta)
        if source and source.exists():
            if include_content:
                add("inputs", f"inputs/data/{source.name}", source.read_bytes(), kind="data")
            else:
                add("inputs", f"inputs/data/{source.name}", None, kind="data", size=source.stat().st_size)
    for doc in session.documents:
        if doc.get("origin") != "upload":
            continue
        source = session.files_dir / doc["name"]
        if source.exists():
            if include_content:
                add("inputs", f"inputs/documents/{source.name}", source.read_bytes(), kind="document")
            else:
                add("inputs", f"inputs/documents/{source.name}", None, kind="document", size=source.stat().st_size)

    # Conversation and plan/handoff context.
    if session.history:
        add("context", "context/conversation.jsonl", _jsonl(session.history), kind="context")
    plan_rows: list[dict[str, Any]] = []
    handoff_rows: list[dict[str, Any]] = []
    event_rows: list[dict[str, Any]] = []

    for run in session.runs.values():
        events = trace.events(run.id)
        for event in events:
            data = event.data
            if event.type == T.PLAN_PROPOSED:
                plan_rows.append({"run_id": run.id, "seq": event.seq, "ts": event.ts, "event": "proposed", "plan": data.get("plan")})
            elif event.type == T.PLAN_APPROVED:
                plan_rows.append({"run_id": run.id, "seq": event.seq, "ts": event.ts, "event": "approved", "plan": data.get("plan"), "edited": data.get("edited")})
            elif event.type == T.STEP_FINISHED:
                handoff_rows.append({"run_id": run.id, "seq": event.seq, "ts": event.ts, **data})
            event_rows.append({"run_id": run.id, **event.to_dict()})

        changes = derive_changes(events)
        add("changes", f"changes/{run.id}.md", changes_to_markdown(changes), run_id=run.id, kind="changes")
        add("changes", f"changes/{run.id}.json", json.dumps(changes, ensure_ascii=False, indent=2), run_id=run.id, kind="changes")
        if run.report:
            add("artifacts", f"artifacts/reports/{run.id}.md", run.report, run_id=run.id, kind="report")
        add("logs", f"logs/runs/{run.id}.md", run_to_markdown(trace, run.id), run_id=run.id, kind="log")

    if plan_rows:
        add("context", "context/plans.jsonl", _jsonl(plan_rows), kind="context")
    if handoff_rows:
        add("context", "context/handoffs.jsonl", _jsonl(handoff_rows), kind="context")
    if event_rows:
        add("logs", "logs/events.jsonl", _jsonl(event_rows), kind="log")
    if session.runs:
        add("artifacts", "artifacts/notebooks/session.ipynb", export_notebook(session), kind="notebook")

    grouped = {category: [entry for entry in entries if entry["category"] == category] for category in CATEGORIES}
    manifest = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "session": session.describe(),
        "categories": grouped,
        "files": entries,
        "total_files": len(entries),
        "total_bytes": sum(entry["size"] for entry in entries),
    }
    return manifest, files


def build_bundle(session: Session, trace: TraceStore) -> bytes:
    manifest, files = build_manifest(session, trace)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, data in files.items():
            archive.writestr(path, data)
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return buffer.getvalue()
