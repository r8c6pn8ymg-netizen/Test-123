"""FinBERT-Sentiment (ProsusAI/finbert), lokal auf der CPU. Nur englische Schlagzeilen."""
from __future__ import annotations

import logging
import os
import re
import threading

# Klassischer HTTP-Download statt Xet-Protokoll: funktioniert zuverlässiger hinter Proxys/Firewalls.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "60")

from . import progress
from .db import Database, utcnow
from .sources.news import title_hash

log = logging.getLogger("atlas.sentiment")
_lock = threading.Lock()
_pipe = None
_load_error: str | None = None


def short_error(exc: Exception) -> str:
    """Lange Tracebacks aus transformers auf die aussagekräftigen Zeilen kürzen."""
    lines = [ln.strip() for ln in str(exc).splitlines() if ln.strip()]
    key = [ln for ln in lines if re.match(r"^[\w.]*(Error|Exception)\b", ln)]
    parts = list(dict.fromkeys(key[-2:])) or lines[:1]
    return (f"{type(exc).__name__}: " + " | ".join(parts))[:400]


def load_model(model_name: str):
    global _pipe, _load_error
    with _lock:
        if _pipe is not None:
            return _pipe
        try:
            from transformers import pipeline  # import erst hier: App läuft auch ohne Modell
            _pipe = pipeline("text-classification", model=model_name, tokenizer=model_name,
                             top_k=None, device=-1)
            _load_error = None
            log.info("FinBERT geladen (%s)", model_name)
        except Exception as exc:  # noqa: BLE001
            _load_error = short_error(exc)
            log.error("FinBERT konnte nicht geladen werden: %s", exc)
            _pipe = None
        return _pipe


def score_titles(pipe, titles: list[str]) -> list[dict]:
    out = []
    for i in range(0, len(titles), 16):
        batch = titles[i:i + 16]
        res = pipe(batch, truncation=True, max_length=128)
        for scores in res:
            p = {s["label"].lower(): float(s["score"]) for s in scores}
            label = max(p, key=p.get)
            out.append({"label": label, "confidence": p[label], "p_pos": p.get("positive", 0.0),
                        "p_neu": p.get("neutral", 0.0), "p_neg": p.get("negative", 0.0)})
    return out


def update_sentiment(db: Database, model_name: str, show_progress: bool = False) -> None:
    rows = db.query("SELECT DISTINCT title FROM news WHERE lang='en'")
    cached = {r["title_hash"] for r in db.query("SELECT title_hash FROM sentiment_cache")}
    pending = []
    seen = set()
    for r in rows:
        h = title_hash(r["title"])
        if h not in cached and h not in seen:
            pending.append((h, r["title"]))
            seen.add(h)
    if show_progress:
        progress.start_phase("sentiment", "Berechne Sentiment (FinBERT)", max(len(pending), 1))
    if not pending:
        if db.get_status("sentiment", "*") is None or _pipe is not None:
            db.set_status("sentiment", "*", True, "Alle Schlagzeilen bereits bewertet (Cache)", "FinBERT lokal")
        if show_progress:
            progress.end_phase("sentiment")
        return
    pipe = load_model(model_name)
    if pipe is None:
        db.set_status("sentiment", "*", False, f"Sentiment nicht verfügbar – Modell lädt nicht: {_load_error}",
                      "FinBERT lokal")
        if show_progress:
            progress.end_phase("sentiment")
        return
    done = 0
    try:
        for i in range(0, len(pending), 32):
            chunk = pending[i:i + 32]
            scores = score_titles(pipe, [t for _, t in chunk])
            now = utcnow()
            with db.connect() as c:
                c.executemany(
                    "INSERT OR REPLACE INTO sentiment_cache(title_hash,title,label,confidence,p_pos,p_neu,p_neg,"
                    "model,scored_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    [(h, t, s["label"], s["confidence"], s["p_pos"], s["p_neu"], s["p_neg"], model_name, now)
                     for (h, t), s in zip(chunk, scores)])
            done += len(chunk)
            if show_progress:
                progress.step(done)
        db.set_status("sentiment", "*", True, f"{done} neue Schlagzeilen bewertet", "FinBERT lokal (CPU)")
    except Exception as exc:  # noqa: BLE001
        msg = f"Sentiment-Berechnung fehlgeschlagen: {type(exc).__name__}: {exc}"
        log.error(msg)
        db.set_status("sentiment", "*", False, msg, "FinBERT lokal")
    if show_progress:
        progress.end_phase("sentiment")
