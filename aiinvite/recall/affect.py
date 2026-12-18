"""Affect projections: word-level patterns and a live state, both derived.

A label means one of its closed-lexicon words literally appeared in the text.
Nothing here is a model guess about hidden feelings: the prompt says so, the
user can switch the state block off by saying so, and a projection failure
must never cost a turn (callers degrade to an empty block).
"""
from __future__ import annotations

import collections
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from aiinvite.recall.episodes import DATA, label_text
from aiinvite.scaffold import is_scaffolding

ASSOC_MIN_COUNT = 3
ASSOC_MIN_RATIO = 0.5
ASSOC_MAX = 4
NOTICE = "以下是从字面用词统计出的规律，不是定论；对方否认，就以对方为准。"
STATE_NOTE = "以上只是按对方说过的话做的字面统计，不是读心；对方否认或说「别分析我」，就立刻放下。"
LOW_MOOD = ("悲伤", "焦虑", "孤独", "害怕", "疲惫", "愤怒")
UP_MOOD = ("开心", "期待")
OFF_RE = re.compile(
    "(别|不要|不用)[^。！？\\n]{0,8}(分析|猜|总结|揣测|读心)[^。！？\\n]{0,6}(我|心情|情绪|状态)"
    "|(别|不要|不用)读心"
)
LOCAL = timezone(timedelta(hours=8))


def _groups():
    """Return (emotion labels, category labels) from the closed lexicon."""
    try:
        raw = json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set(), set()
    emotions = set((raw.get("emotions") or {}).keys())
    categories = set((raw.get("categories") or {}).keys())
    return emotions, categories


@dataclass(frozen=True)
class Association:
    """One category -> emotion pattern seen in several user turns."""

    category: str
    emotion: str
    count: int
    total: int
    evidence: tuple[str, ...]


def derive_associations(events) -> tuple[Association, ...]:
    """Count (category, emotion) pairs over real user turns; keep the solid ones."""
    emotions, categories = _groups()
    totals: collections.Counter = collections.Counter()
    pairs: collections.Counter = collections.Counter()
    evidence: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    seen_texts: set[str] = set()
    for event in events:
        if getattr(event, "role", None) != "user":
            continue
        text = (getattr(event, "text", "") or "").strip()
        if not text or is_scaffolding(text):
            continue
        # A retried diary line must not count as ten separate patterns.
        if text in seen_texts:
            continue
        seen_texts.add(text)
        labels = set(label_text(text))
        found_categories = labels & categories
        found_emotions = labels & emotions
        for category in found_categories:
            totals[category] += 1
            for emotion in found_emotions:
                pairs[(category, emotion)] += 1
                evidence[(category, emotion)].append(str(event.event_id))
    found_list: list[Association] = []
    for (category, emotion), count in pairs.items():
        total = totals[category]
        if count < ASSOC_MIN_COUNT or total < ASSOC_MIN_COUNT:
            continue
        if count * 2 < total:
            continue
        found_list.append(Association(
            category, emotion, count, total, tuple(evidence[(category, emotion)]),
        ))
    found_list.sort(key=lambda item: (-item.count, item.category, item.emotion))
    return tuple(found_list[:ASSOC_MAX])


def render_associations(associations) -> str:
    """Render the pattern lines; empty string when there are none."""
    lines = [
        "- 说到「%s」时，你更常带着「%s」（%d/%d 次）"
        % (item.category, item.emotion, item.count, item.total)
        for item in associations
    ]
    if not lines:
        return ""
    return NOTICE + "\n" + "\n".join(lines)


@dataclass(frozen=True)
class UserState:
    """What the last two weeks of turns say about how things are going."""

    turns_7d: int
    turns_prev_7d: int
    night_share: float
    emotions: tuple[tuple[str, int], ...]
    categories: tuple[tuple[str, int], ...]
    advice: tuple[str, ...]


def _parse(stamp):
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def derive_state(events, anchor: str | None = None) -> UserState | None:
    """Return the current state, or None when there is no signal to speak of.

    The clock is the newest evidence stamp (deterministic), not the wall
    clock. Any user turn in the last 30 days that asks not to be analysed
    switches the whole block off.
    """
    users = [
        event for event in events
        if getattr(event, "role", None) == "user"
        and (getattr(event, "text", "") or "").strip()
        and not is_scaffolding(event.text)
    ]
    if not users:
        return None
    stamps = [moment for moment in (_parse(getattr(event, "stamp", "")) for event in events) if moment]
    if not stamps:
        return None
    end = _parse(anchor) if anchor else max(stamps)
    if end is None:
        return None
    start = end - timedelta(days=7)
    before = end - timedelta(days=14)
    off_from = end - timedelta(days=30)
    recent = []
    previous_turns = 0
    night = 0
    for event in users:
        moment = _parse(getattr(event, "stamp", ""))
        if moment is None:
            continue
        if moment >= off_from and OFF_RE.search(event.text or ""):
            return None
        if moment >= start:
            recent.append(event)
            if moment.astimezone(LOCAL).hour in (22, 23, 0, 1, 2, 3):
                night += 1
        elif moment >= before:
            previous_turns += 1
    if not recent:
        return None
    emotions: collections.Counter = collections.Counter()
    categories: collections.Counter = collections.Counter()
    for event in recent:
        labels = label_text(event.text)
        for label in labels:
            if label in LOW_MOOD or label in UP_MOOD:
                emotions[label] += 1
            else:
                categories[label] += 1
    low = sum(emotions[label] for label in LOW_MOOD)
    up = sum(emotions[label] for label in UP_MOOD)
    share = night / len(recent)
    advice: list[str] = []
    if low > 0 and up > low:
        advice.append("整体是轻松的，偶尔有点累：别把疲惫当大事，顺着聊。")
    elif low > 0:
        advice.append("先接住情绪，别急着讲道理或给方案，别连续追问。")
    elif up > 0:
        advice.append("话里是轻松或期待的，跟着聊，别突然上价值。")
    if previous_turns >= 4 and len(recent) * 2 <= previous_turns:
        advice.append("这周来得比上周少：别问为什么、别施压，轻松一点。")
    if share >= 0.5 and len(recent) >= 3:
        advice.append("多半在深夜说话：回复短一点，别拉着聊很久。")
    changed = bool(advice)
    if not changed:
        return None
    return UserState(
        len(recent), previous_turns, share,
        tuple(emotions.most_common()), tuple(categories.most_common()),
        tuple(advice),
    )


def render_state(state: UserState | None) -> str:
    """Render the state block; empty string when there is no state."""
    if state is None:
        return ""
    lines = [
        "- 最近 7 天：对方说了 %d 句（前 7 天 %d 句），深夜占 %d%%。"
        % (state.turns_7d, state.turns_prev_7d, round(state.night_share * 100)),
    ]
    if state.emotions:
        lines.append("- 用词里的情绪：" + "、".join("%s %d" % pair for pair in state.emotions))
    if state.categories:
        lines.append("- 说到的话题：" + "、".join("%s %d" % pair for pair in state.categories[:4]))
    lines.append("- 回应方式：" + "".join(state.advice))
    lines.append("- " + STATE_NOTE)
    return "\n".join(lines)
