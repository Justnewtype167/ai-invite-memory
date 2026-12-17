# -*- coding: utf-8 -*-
"""Episodes: time-grouped memory, quiet unless the query points at one."""
from __future__ import annotations

import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aiinvite.capsule import append_event, init_store, seal_store
from aiinvite.host import EPISODE_HEADER, HostSession
from aiinvite.kernel.kernel import EvidenceEvent
from aiinvite.recall.episodes import (
    derive_episodes,
    is_synthetic,
    label_text,
    render_episodes,
    select_episodes,
)


def event(number, stamp, role, text):
    return EvidenceEvent(
        "ev_%06d" % number, stamp, "turn", None, text, role=role,
    )


class TestEpisodes(unittest.TestCase):
    def test_gap_splits_into_episodes(self) -> None:
        events = [
            event(1, "2026-12-01T09:00:00Z", "user", "今天好疲惫"),
            event(2, "2026-12-01T09:01:00Z", "assistant", "去睡一会儿"),
            event(3, "2026-12-01T17:00:00Z", "user", "我爱喝茶"),
            event(4, "2026-12-01T17:01:00Z", "assistant", "记住了"),
        ]
        episodes = derive_episodes(events)
        self.assertEqual(len(episodes), 2)
        self.assertEqual(episodes[0].title, "今天好疲惫")
        self.assertEqual(episodes[1].title, "我爱喝茶")
        self.assertIn("疲惫", episodes[0].labels)
        self.assertEqual(episodes[1].event_ids, ("ev_000003", "ev_000004"))

    def test_injected_prompt_never_becomes_a_title(self) -> None:
        self.assertTrue(is_synthetic("（内部指令，回复中不要提及；只输出这条消息本身）用户刚刚完成了今天的打卡任务"))
        self.assertTrue(is_synthetic("现在 Closure: () => String from Function"))
        self.assertFalse(is_synthetic("今天好累"))
        self.assertTrue(is_synthetic("用户刚完成打卡：「喝水8杯」，本轮第 4 天 / 共 21 天"))
        self.assertTrue(is_synthetic("今天的「精读1章」完成啦，已经坚持 40 天了。AI 看到：一页书"))
        events = [
            event(1, "2026-12-01T09:00:00Z", "user", "（内部指令，回复中不要提及；只输出这条消息本身）打卡"),
            event(2, "2026-12-01T09:01:00Z", "assistant", "今天也辛苦你了"),
        ]
        episodes = derive_episodes(events)
        self.assertEqual(len(episodes), 1)
        self.assertEqual(episodes[0].title, "今天也辛苦你了")

    def test_check_in_scaffolding_is_not_a_title(self) -> None:
        events = [
            event(1, "2026-12-01T09:00:00Z", "user", "用户刚完成打卡：「喝水8杯」，本轮第 4 天 / 共 21 天。"),
            event(2, "2026-12-01T09:01:00Z", "user", "今天水喝够了，八杯，一天就这么混过去。"),
        ]
        episodes = derive_episodes(events)
        self.assertEqual(episodes[0].title, "今天水喝够了，八杯，一天就这么混过去。")

    def test_labels_are_literal_only(self) -> None:
        self.assertIn("孤独", label_text("一个人吃饭，好孤独"))
        self.assertNotIn("悲伤", label_text("一个人吃饭，好孤独"))
        self.assertEqual(label_text("今天天气不错"), ())

    def test_time_cue_selects_newest_episodes(self) -> None:
        episodes = derive_episodes([
            event(1, "2026-12-01T09:00:00Z", "user", "今天加班到很晚"),
            event(2, "2026-12-05T09:00:00Z", "user", "我失眠了"),
        ])
        picked = select_episodes(episodes, "记得那晚吗")
        self.assertEqual([episode.number for episode in picked], [1, 2])
        self.assertEqual(select_episodes(episodes, "记得那晚吗", limit=1)[0].number, 2)
        self.assertEqual(select_episodes(episodes, "嗯"), ())

    def test_query_words_select_the_matching_episode(self) -> None:
        episodes = derive_episodes([
            event(1, "2026-12-01T09:00:00Z", "user", "今天加班到很晚"),
            event(2, "2026-12-05T09:00:00Z", "user", "我失眠了"),
        ])
        picked = select_episodes(episodes, "今天加班到很晚")
        self.assertEqual([episode.number for episode in picked], [1])

    def test_label_lets_a_paraphrase_reach_the_episode(self) -> None:
        episodes = derive_episodes([
            event(1, "2026-12-01T09:00:00Z", "user", "今天加班到很晚"),
        ])
        self.assertIn("工作", episodes[0].labels)
        picked = select_episodes(episodes, "工作上的事烦死了")
        self.assertEqual([episode.number for episode in picked], [1])
        self.assertEqual([episode.number for episode in select_episodes(episodes, "加班")], [1])
        self.assertEqual([episode.number for episode in select_episodes(episodes, "失眠")], [])

    def test_filler_word_never_selects(self) -> None:
        episodes = derive_episodes([
            event(1, "2026-12-01T09:00:00Z", "user", "嗯，偶有所感"),
        ])
        self.assertEqual(select_episodes(episodes, "嗯"), ())

    def test_render_names_date_evidence_and_size(self) -> None:
        episodes = derive_episodes([
            event(1, "2026-12-01T09:00:00Z", "user", "今天加班到很晚"),
            event(2, "2026-12-01T09:01:00Z", "assistant", "早点休息"),
        ])
        text = render_episodes(episodes)
        self.assertIn("2026-12-01", text)
        self.assertIn("〔今天加班到很晚〕", text)
        self.assertIn("证据 ev_000001–ev_000002，共 2 条", text)
        self.assertIn("涉及：工作", text)

    def test_prompt_gets_the_block_only_when_cued(self) -> None:
        root = pathlib.Path(tempfile.mkdtemp(prefix="episode_"))
        self.addCleanup(shutil.rmtree, root, True)
        store = root / "m"
        init_store(store)
        append_event(store, "user", "我爱喝茶", "2026-12-01T09:00:00Z")
        append_event(store, "assistant", "记住了", "2026-12-01T09:01:00Z")
        seal_store(store)
        session = HostSession(store, "deepseek-chat", budget=4096,
                              now="2026-12-02T09:00:00+08:00")
        self.assertIn(EPISODE_HEADER, session.prompt_for("记得那天我说的吗"))
        self.assertNotIn(EPISODE_HEADER, session.prompt_for("嗯"))


if __name__ == "__main__":
    unittest.main()
