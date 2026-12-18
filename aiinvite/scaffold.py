"""Turns the app injected rather than a person typing them.

The app sends internal instructions, check-in prompts, page context and one
leaked JS closure as user messages. They stay in the chain (append-only), but
they are not the user words: they must not set a name or a preference, title
an episode, or fill the recall context. One detector is shared by the write
path (serve), the card, the episode projection and the prompt assembly.
"""
from __future__ import annotations

import re

SCAFFOLD_PREFIXES = (
    "（内部指令", "(内部指令", "用户刚刚完成", "用户刚完成", "当前时段：",
    "当前时段:", "今日打卡任务：", "今日打卡任务:", "对话内容：", "对话内容:",
    "现在 Closure", "现在Closure", "本周刚开始", "我刚走进",
)
SCAFFOLD_MARKERS = (
    "内部指令，回复中不要提及", "Closure: () =>", "AI 看到：", "本轮第",
    "已坚持打卡", "今日任务进度", "下一个未完成的是", "完成啦，已经坚持",
)
_NOW_CLOSURE = re.compile(r"^现在\s*Closure:\s*\(\)\s*=>")


def is_scaffolding(text: str) -> bool:
    """Return whether a turn was injected by the app, not typed by a person."""
    body = (text or "").strip()
    if not body:
        return True
    if body.startswith(SCAFFOLD_PREFIXES):
        return True
    if _NOW_CLOSURE.match(body):
        return True
    return any(marker in body for marker in SCAFFOLD_MARKERS)
