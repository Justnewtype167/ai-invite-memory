# -*- coding: utf-8 -*-
"""Scaffolding filter, word patterns, live state and the dream inbox."""
from __future__ import annotations

import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aiinvite.capsule import append_event, init_store, seal_store
from aiinvite.dream import consolidate, load_proposals
from aiinvite.host import HostSession, NOTICE_HEADER, STATE_HEADER
from aiinvite.kernel.compiler import compile_kernel, read_evidence
from aiinvite.kernel.kernel import EvidenceEvent, Policy
from aiinvite.recall.affect import derive_associations, derive_state, render_associations
from aiinvite.serve import MemoryService
from aiinvite.scaffold import is_scaffolding


def event(number, stamp, role, text):
    return EvidenceEvent("ev_%06d" % number, stamp, "turn", None, text, role=role)


class TestScaffolding(unittest.TestCase):
    def test_app_prompts_are_detected(self) -> None:
        self.assertTrue(is_scaffolding("用户刚完成打卡：「喝水8杯」，本轮第 4 天 / 共 21 天"))
        self.assertTrue(is_scaffolding("（内部指令，回复中不要提及；只输出这条消息本身）"))
        self.assertTrue(is_scaffolding("现在 Closure: () => String from Function"))
        self.assertTrue(is_scaffolding("今天的「精读1章」完成啦，已经坚持 40 天了。AI 看到：一页书"))
        self.assertFalse(is_scaffolding("今天好累"))

    def test_serve_does_not_record_scaffolding(self) -> None:
        root = pathlib.Path(tempfile.mkdtemp(prefix="scaffold_serve_"))
        self.addCleanup(shutil.rmtree, root, True)
        service = MemoryService(root, "deepseek-chat")
        first = service.turn("user-1", "用户刚完成打卡：「喝水8杯」，本轮第 4 天 / 共 21 天")
        self.assertTrue(first.get("skipped"))
        evidence = root / "user-1" / "evidence"
        self.assertEqual(sum(1 for _ in evidence.glob("*.jsonl")), 0)
        second = service.turn("user-1", "今天好累")
        self.assertFalse(second.get("skipped"))
        self.assertEqual(len(read_evidence(root / "user-1")), 1)

    def test_card_ignores_scaffolding(self) -> None:
        root = pathlib.Path(tempfile.mkdtemp(prefix="scaffold_card_"))
        self.addCleanup(shutil.rmtree, root, True)
        store = root / "m"
        init_store(store)
        append_event(store, "user", "（内部指令，回复中不要提及）以后叫我节奏大师", "2026-12-01T09:00:00Z")
        seal_store(store)
        session = HostSession(store, "deepseek-chat", budget=4096, now="2026-12-02T09:00:00+08:00")
        prompt = session.prompt_for("嗯")
        self.assertNotIn("节奏大师", prompt)


class TestPatternsAndState(unittest.TestCase):
    def test_pattern_needs_repeated_distinct_lines(self) -> None:
        events = [
            event(1, "2026-12-01T09:00:00Z", "user", "工作好焦虑"),
            event(2, "2026-12-02T09:00:00Z", "user", "工作压力好大，焦虑"),
            event(3, "2026-12-03T09:00:00Z", "user", "工作让我紧张"),
            event(4, "2026-12-04T09:00:00Z", "user", "工作好焦虑"),
        ]
        found = derive_associations(events)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0].category, found[0].emotion), ("工作", "焦虑"))
        self.assertEqual(found[0].count, 3)
        self.assertIn("工作", render_associations(found))
        self.assertEqual(derive_associations(events[:2]), ())

    def test_state_reports_and_advises(self) -> None:
        events = [
            event(1, "2026-12-01T09:00:00Z", "user", "今天好孤独"),
            event(2, "2026-12-02T09:00:00Z", "user", "有点难过"),
            event(3, "2026-12-03T09:00:00Z", "assistant", "我在"),
        ]
        state = derive_state(events)
        self.assertIsNotNone(state)
        self.assertEqual(state.turns_7d, 2)
        self.assertTrue(any("接住情绪" in line for line in state.advice))

    def test_state_can_be_switched_off(self) -> None:
        events = [
            event(1, "2026-12-01T09:00:00Z", "user", "好焦虑"),
            event(2, "2026-12-02T09:00:00Z", "user", "别分析我情绪了"),
        ]
        self.assertIsNone(derive_state(events))

    def test_host_injects_blocks(self) -> None:
        root = pathlib.Path(tempfile.mkdtemp(prefix="affect_host_"))
        self.addCleanup(shutil.rmtree, root, True)
        store = root / "m"
        init_store(store)
        lines = [
            ("2026-12-01T09:00:00Z", "工作好焦虑"),
            ("2026-12-02T09:00:00Z", "工作压力好大，焦虑"),
            ("2026-12-03T09:00:00Z", "工作让我紧张"),
        ]
        for index, (stamp, text) in enumerate(lines):
            append_event(store, "user", text, stamp)
            append_event(store, "assistant", "我在呢", "2026-12-0%dT09:01:00Z" % (index + 1))
        seal_store(store)
        session = HostSession(store, "deepseek-chat", budget=4096, now="2026-12-04T09:00:00+08:00")
        prompt = session.prompt_for("工作好难")
        self.assertIn(NOTICE_HEADER, prompt)
        self.assertIn(STATE_HEADER, prompt)


class TestDream(unittest.TestCase):
    def _store(self, lines, prefix):
        root = pathlib.Path(tempfile.mkdtemp(prefix=prefix))
        self.addCleanup(shutil.rmtree, root, True)
        store = root / "m"
        init_store(store)
        for index, (stamp, text) in enumerate(lines):
            append_event(store, "user", text, stamp)
            append_event(store, "assistant", "嗯", stamp.replace("09:00", "09:01"))
        seal_store(store)
        return store

    def test_low_mood_episodes_propose_trait_without_touching_evidence(self) -> None:
        store = self._store([
            ("2026-12-01T09:00:00Z", "今天好难过"),
            ("2026-12-03T09:00:00Z", "好孤独"),
            ("2026-12-05T09:00:00Z", "还是很伤心"),
        ], "dream_trait_")
        before_events = len(read_evidence(store))
        kid_before = compile_kernel(store, Policy()).kid
        doc = consolidate(store)
        self.assertEqual(len(read_evidence(store)), before_events)
        self.assertEqual(compile_kernel(store, Policy()).kid, kid_before)
        kinds = [item["kind"] for item in doc["proposals"]]
        self.assertIn("trait", kinds)
        trait = [item for item in doc["proposals"] if item["kind"] == "trait"][0]
        self.assertEqual(trait["text"], "温柔")
        self.assertEqual(trait["status"], "pending")
        again = consolidate(store)
        self.assertEqual(len(again["proposals"]), len(doc["proposals"]))

    def test_patterns_become_pattern_proposals(self) -> None:
        store = self._store([
            ("2026-12-01T09:00:00Z", "工作好焦虑"),
            ("2026-12-02T09:00:00Z", "工作压力好大，焦虑"),
            ("2026-12-03T09:00:00Z", "工作让我紧张"),
        ], "dream_pattern_")
        doc = consolidate(store)
        patterns = [item for item in doc["proposals"] if item["kind"] == "pattern"]
        self.assertEqual(len(patterns), 1)
        self.assertIn("工作", patterns[0]["text"])
        self.assertEqual(len(load_proposals(store)), len(doc["proposals"]))


if __name__ == "__main__":
    unittest.main()
