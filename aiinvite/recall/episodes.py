"""Episodes: what the two of you lived through, grouped by time.

An episode is a run of turns with no gap longer than EPISODE_GAP_HOURS.
It is a derived projection, recomputed from evidence on demand: nothing here
is written into the store, the chain or the kid. The block is injected into
the prompt only when the query points at an episode (a time cue such as
"那晚", or shared words), so ordinary turns pay nothing for it.

Two data-quality rules come from production:
* some "user" turns are internal instructions the app injected (check-in
  prompts, a leaked JS Closure string); they never become a title or a
  label, though they stay in the episode evidence;
* affect labels are a closed lexicon (data/affect.json), matched literally.
  They say "these words appeared", never "this is how you felt": a word that
  is not in the text cannot be labelled, so the block cannot invent a mood.
"""
from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass
from datetime import datetime

from aiinvite.recall.tokenizer import bigrams

DATA = pathlib.Path(__file__).resolve().parent / "data" / "affect.json"
EPISODE_GAP_HOURS = 6
TITLE_CHARS = 24
BIGRAM_MIN = 2
EPISODE_LIMIT = 2

TIME_CUES = (
    "那晚", "那天", "那次", "当初", "当时", "之前", "以前", "上次",
    "记得", "昨晚", "前几天", "那会儿", "那时候",
)
# Internal instructions the app injects as if the user said them.
SYNTHETIC_PREFIXES = (
    "（内部指令", "(内部指令", "用户刚刚完成", "用户刚完成", "当前时段：",
    "当前时段:", "今日打卡任务：", "今日打卡任务:", "对话内容：", "对话内容:",
    "现在 Closure", "现在Closure", "本周刚开始", "我刚走进",
)
SYNTHETIC_MARKERS = (
    "内部指令，回复中不要提及", "Closure: () =>", "AI 看到：", "本轮第",
    "已坚持打卡", "今日任务进度", "下一个未完成的是", "完成啦，已经坚持",
)


@dataclass(frozen=True)
class Episode:
    """One time-contiguous run of turns, with the words that identify it."""

    number: int
    start: str
    end: str
    event_ids: tuple[str, ...]
    title: str
    labels: tuple[str, ...]
    text: str


def load_affect(path: pathlib.Path | None = None) -> dict[str, tuple[str, ...]]:
    """Return label -> literal terms, one flat table for emotions and categories."""
    target = path if path is not None else DATA
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    table: dict[str, tuple[str, ...]] = {}
    for group in ("emotions", "categories"):
        bucket = raw.get(group) if isinstance(raw, dict) else None
        if not isinstance(bucket, dict):
            continue
        for label, terms in bucket.items():
            if isinstance(terms, list) and terms:
                table[str(label)] = tuple(str(term) for term in terms)
    return table


def is_synthetic(text: str) -> bool:
    """Return whether a user turn was injected by the app, not typed by a person."""
    body = (text or "").strip()
    if not body:
        return True
    if body.startswith(SYNTHETIC_PREFIXES):
        return True
    return any(marker in body for marker in SYNTHETIC_MARKERS)


def _parse(stamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def label_text(text: str, affect: dict[str, tuple[str, ...]] | None = None) -> tuple[str, ...]:
    """Return the closed-lexicon labels whose words literally appear in the text."""
    table = load_affect() if affect is None else affect
    body = text or ""
    return tuple(label for label, terms in table.items() if any(term in body for term in terms))


def derive_episodes(events, gap_hours: float = EPISODE_GAP_HOURS,
                    affect: dict[str, tuple[str, ...]] | None = None):
    """Group turns into episodes and title each one from what the user said."""
    table = load_affect() if affect is None else affect
    grouped: list[list] = []
    current: list = []
    previous: datetime | None = None
    for event in events:
        if getattr(event, "role", None) not in ("user", "assistant"):
            continue
        if not (getattr(event, "text", "") or "").strip():
            continue
        moment = _parse(getattr(event, "stamp", ""))
        if previous is not None and moment is not None:
            if (moment - previous).total_seconds() > gap_hours * 3600:
                if current:
                    grouped.append(current)
                current = []
        current.append(event)
        previous = moment
    if current:
        grouped.append(current)

    episodes: list[Episode] = []
    for number, group in enumerate(grouped, start=1):
        user_lines = [
            _clean(event.text) for event in group
            if event.role == "user" and not is_synthetic(event.text)
        ]
        assistant_lines = [
            _clean(event.text) for event in group
            if event.role == "assistant" and _clean(event.text)
        ]
        spoken = " ".join(line for line in user_lines if line)
        if not spoken:
            # A day of injected prompts only: still an episode, but it reaches
            # the block only if the query words match the assistant reply.
            spoken = " ".join(assistant_lines)
        if not spoken:
            continue
        # Prefer a line a person could have typed: the first substantial one,
        # else the longest, else what the companion said back.
        substantial = [line for line in user_lines if len(line) >= 6]
        if substantial:
            title = substantial[0]
        elif user_lines:
            title = max(user_lines, key=len)
        else:
            title = assistant_lines[0] if assistant_lines else spoken
        if len(title) > TITLE_CHARS:
            title = title[:TITLE_CHARS].rstrip() + "…"
        labels = label_text(spoken, table)
        episodes.append(Episode(
            number=number,
            start=str(group[0].stamp),
            end=str(group[-1].stamp),
            event_ids=tuple(str(event.event_id) for event in group),
            title=title,
            labels=labels,
            text=spoken,
        ))
    return tuple(episodes)


def select_episodes(episodes, query: str, limit: int = EPISODE_LIMIT):
    """Return up to limit episodes the query points at, newest first on ties.

    Without a time cue an episode must share at least BIGRAM_MIN bigrams
    with the query, or carry a label the query names; that keeps the block
    quiet on ordinary turns. With a cue the every episode is a candidate and
    the newest/most overlapping ones win.
    """
    text = (query or "").strip()
    if not text or not episodes:
        return ()
    cue = any(word in text for word in TIME_CUES)
    # Single-character runs ("嗯") are fillers, not a search; only real
    # bigrams and lexicon labels select an episode.
    wanted = {piece for piece in bigrams(text).split() if len(piece) >= 2}
    episode_labels = {label for episode in episodes for label in episode.labels}
    wanted_labels = set(label_text(text)) & episode_labels
    rows = []
    for index, episode in enumerate(episodes):
        shared = len(wanted & set(bigrams(episode.text + " " + " ".join(episode.labels)).split()))
        label_hit = len(set(episode.labels) & wanted_labels)
        if not cue and not label_hit:
            # At least one shared bigram, and at least half the query's
            # bigrams: a single word like "喝茶" matches, a long sentence
            # that merely contains "今天" does not.
            if shared < 1 or shared * 2 < max(1, len(wanted)):
                continue
        score = shared + 2 * label_hit
        if cue:
            score += 1
        rows.append((score, index, episode))
    if not rows:
        return ()
    rows.sort(key=lambda row: (row[0], row[1]), reverse=True)
    chosen = [row[2] for row in rows[:max(0, limit)]]
    chosen.sort(key=lambda episode: episode.number)
    return tuple(chosen)


def render_episodes(episodes) -> str:
    """Render episodes as short dated lines; empty string when there are none."""
    lines = []
    for episode in episodes:
        day = episode.start[:10]
        span = episode.event_ids[0] + "–" + episode.event_ids[-1]
        extras = []
        if episode.labels:
            extras.append("涉及：" + "、".join(episode.labels))
        extras.append("证据 " + span + "，共 %d 条" % len(episode.event_ids))
        lines.append("- %s 〔%s〕（%s）" % (day, episode.title, "；".join(extras)))
    return "\n".join(lines)
