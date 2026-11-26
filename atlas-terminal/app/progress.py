"""Fortschrittsanzeige für den Initial-Load und laufende Jobs (im Speicher)."""
from __future__ import annotations

import threading

_lock = threading.Lock()
_state: dict = {"active": False, "label": "", "done": 0, "total": 0, "phase": "", "phases_done": []}


def start_phase(phase: str, label: str, total: int) -> None:
    with _lock:
        _state.update(active=True, phase=phase, label=label, done=0, total=total)


def step(done: int | None = None) -> None:
    with _lock:
        _state["done"] = _state["done"] + 1 if done is None else done


def end_phase(phase: str) -> None:
    with _lock:
        if phase not in _state["phases_done"]:
            _state["phases_done"].append(phase)


def set_active(active: bool) -> None:
    with _lock:
        _state["active"] = active
        if not active:
            _state.update(label="", done=0, total=0, phase="")


def snapshot() -> dict:
    with _lock:
        return dict(_state, phases_done=list(_state["phases_done"]))
