"""Nightly consolidation: read the evidence, leave proposals, change nothing.

The job is deliberately rule-based: it derives episodes, word patterns and
the live state, then writes a proposal inbox at <store>/.dreams/proposals.json.
It never appends an evidence event, never edits a card and never approves
anything: canon only moves when a person approves a proposal, exactly like a
trait proposal (a directive whose target is the proposal and whose text
matches). Pending proposals are not evidence and never reach a prompt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from datetime import datetime, timedelta

from aiinvite.kernel.compiler import read_evidence
from aiinvite.recall.affect import LOW_MOOD, derive_associations, derive_state, render_state
from aiinvite.recall.episodes import derive_episodes

DREAMS_DIR = ".dreams"
DREAMS_FILE = "proposals.json"
TRAIT_NAME = "温柔"
TRAIT_MIN_EPISODES = 3
WINDOW_DAYS = 14


def _parse(stamp):
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _id(kind: str, text: str) -> str:
    digest = hashlib.sha256((kind + "|" + text).encode("utf-8")).hexdigest()
    return "dp-" + digest[:10]


def load_proposals(store: pathlib.Path) -> list[dict]:
    path = pathlib.Path(store) / DREAMS_DIR / DREAMS_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = raw.get("proposals") if isinstance(raw, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def consolidate(store) -> dict:
    """Derive proposals for one store and merge them into its inbox."""
    store = pathlib.Path(store)
    events = read_evidence(store)
    existing = load_proposals(store)
    known = {str(item.get("id")): item for item in existing}
    if not events:
        return {"head": "", "proposals": existing}
    head = str(events[-1].event_id)
    anchor = max(
        (moment for moment in (_parse(getattr(event, "stamp", "")) for event in events) if moment),
        default=None,
    )
    new_items: list[dict] = []
    if anchor is not None:
        cutoff = anchor - timedelta(days=WINDOW_DAYS)
        episodes = derive_episodes(events)
        low = [episode for episode in episodes
               if any(label in LOW_MOOD for label in episode.labels)]
        recent_low = [episode for episode in low
                      if (moment := _parse(episode.end)) is not None and moment >= cutoff]
        if len(recent_low) >= TRAIT_MIN_EPISODES:
            evidence = [eid for episode in recent_low for eid in episode.event_ids][-10:]
            new_items.append({
                "id": _id("trait", TRAIT_NAME),
                "kind": "trait",
                "text": TRAIT_NAME,
                "reason": "最近 %d 天里有 %d 段情节出现低落用词：%s"
                          % (WINDOW_DAYS, len(recent_low),
                             "、".join(episode.title for episode in recent_low[-3:])),
                "evidence": evidence,
                "status": "pending",
            })
    state = derive_state(events)
    if state is not None:
        text = "最近 7 天对方说了 %d 句（前 7 天 %d 句），深夜占 %d%%" % (
            state.turns_7d, state.turns_prev_7d, round(state.night_share * 100))
        if state.emotions:
            text += "；情绪词：" + "、".join("%s %d" % pair for pair in state.emotions)
        if state.categories:
            text += "；话题：" + "、".join("%s %d" % pair for pair in state.categories[:3])
        new_items.append({
            "id": _id("observation", text),
            "kind": "observation",
            "text": text,
            "reason": "从最近 7/14 天的字面用词与句数统计；只是观察，不是结论",
            "evidence": [str(event.event_id) for event in events[-6:]],
            "status": "info",
        })
    for item in derive_associations(events):
        text = "当提到「%s」时，常伴随「%s」" % (item.category, item.emotion)
        new_items.append({
            "id": _id("pattern", text),
            "kind": "pattern",
            "text": text,
            "reason": "%d/%d 次「%s」的发言同时出现「%s」用词" % (item.count, item.total, item.category, item.emotion),
            "evidence": list(item.evidence[-8:]),
            "status": "pending",
        })
    for item in new_items:
        if item["id"] not in known:
            existing.append(item)
            known[item["id"]] = item
    target = store / DREAMS_DIR / DREAMS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    doc = {"v": 1, "head": head, "anchor": anchor.isoformat() if anchor else "",
           "proposals": existing}
    target.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=1), encoding="utf-8")
    return doc


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Nightly consolidation: proposals only, never evidence")
    parser.add_argument("--root", required=True, help="directory holding one store per user")
    parser.add_argument("--min-events", type=int, default=10)
    args = parser.parse_args(argv)
    root = pathlib.Path(args.root)
    done = 0
    for store in sorted(root.iterdir()):
        if not store.is_dir() or store.name.startswith("."):
            continue
        evidence = store / "evidence"
        if not evidence.is_dir():
            continue
        try:
            events = read_evidence(store)
            if len(events) < args.min_events:
                continue
            before = len(read_evidence(store))
            doc = consolidate(store)
            after = len(read_evidence(store))
            pending = sum(1 for item in doc["proposals"] if item.get("status") == "pending")
            print("%s head=%s events=%d->%d pending=%d"
                  % (store.name, doc["head"], before, after, pending))
            done += 1
        except Exception as exc:  # noqa: BLE001 - one store must not stop the job
            print("%s FAILED %s" % (store.name, exc), file=sys.stderr)
    print("dream: %d stores" % done)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())