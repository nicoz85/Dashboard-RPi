from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

DEMO_TASKS = [
    "Annaffiare le piante",
    "Preparare la lista della spesa",
    "Prenotare la prossima gita",
]


class TaskStore:
    """Attività locali persistite in JSON con scrittura atomica.

    Questa è l'interfaccia che in futuro potrà essere sostituita da
    Google Tasks senza cambiare il frontend.
    """

    def __init__(self, path: str | Path, seed_demo: bool = False):
        self.path = Path(path)
        self.lock = threading.Lock()
        if seed_demo and not self.path.exists():
            now = _now()
            self._write(
                [
                    {"id": uuid.uuid4().hex, "title": title, "done": False,
                     "created_at": now, "completed_at": None, "source": "demo"}
                    for title in DEMO_TASKS
                ]
            )

    def list(self) -> list[dict]:
        with self.lock:
            return self._read()

    def add(self, title: str) -> dict:
        title = " ".join(str(title).split())[:160]
        if not title:
            raise ValueError("Il titolo dell'attività è vuoto")
        task = {
            "id": uuid.uuid4().hex,
            "title": title,
            "done": False,
            "created_at": _now(),
            "completed_at": None,
            "source": "local",
        }
        with self.lock:
            tasks = self._read()
            tasks.append(task)
            self._write(tasks)
        return task

    def update(self, task_id: str, *, done: bool | None = None, title: str | None = None) -> dict:
        with self.lock:
            tasks = self._read()
            for task in tasks:
                if task["id"] == task_id:
                    if title is not None:
                        clean = " ".join(str(title).split())[:160]
                        if not clean:
                            raise ValueError("Il titolo dell'attività è vuoto")
                        task["title"] = clean
                    if done is not None:
                        task["done"] = bool(done)
                        task["completed_at"] = _now() if done else None
                    self._write(tasks)
                    return task
        raise KeyError(task_id)

    def delete(self, task_id: str) -> None:
        with self.lock:
            tasks = self._read()
            remaining = [task for task in tasks if task["id"] != task_id]
            if len(remaining) == len(tasks):
                raise KeyError(task_id)
            self._write(remaining)

    def clear_completed(self) -> int:
        with self.lock:
            tasks = self._read()
            remaining = [task for task in tasks if not task["done"]]
            self._write(remaining)
            return len(tasks) - len(remaining)

    def _read(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return data if isinstance(data, list) else []

    def _write(self, tasks: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
