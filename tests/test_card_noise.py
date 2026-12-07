# -*- coding: utf-8 -*-
"""Sentence tails and 别的 must not become card facts."""
from __future__ import annotations

import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aiinvite.capsule import append_event, init_store, seal_store
from aiinvite.kernel.kernel import Policy
from aiinvite.persona import build_persona_view


class TestCardNoise(unittest.TestCase):
    def _card(self, lines):
        root = pathlib.Path(tempfile.mkdtemp(prefix="card_noise_"))
        self.addCleanup(shutil.rmtree, root, True)
        store = root / "m"
        init_store(store)
        for index, text in enumerate(lines):
            append_event(store, "user", text, f"2026-11-0{index + 1}T09:00:00+08:00")
        seal_store(store)
        view = build_persona_view(store, policy=Policy(now="2026-11-01T10:00:00+08:00"))
        return view.user_card.to_payload()

    def test_biede_is_not_a_prohibition(self) -> None:
        """「别的什么你叫得出口」 must not create 忌称 得出口."""
        card = self._card(["别的什么你叫得出口"])
        self.assertEqual([item["text"] for item in card["address"]["never"]], [])

    def test_dislike_tail_is_dropped(self) -> None:
        """「我不喜欢你了」 stores nothing, not 你了 or 你."""
        card = self._card(["不然我不喜欢你了"])
        self.assertEqual([item["text"] for item in card["prefs"]["dislike"]], [])

    def test_real_preferences_survive(self) -> None:
        card = self._card(["我喜欢朗香教堂", "我不喜欢猫"])
        self.assertEqual([item["text"] for item in card["prefs"]["like"]], ["朗香教堂"])
        self.assertEqual([item["text"] for item in card["prefs"]["dislike"]], ["猫"])


if __name__ == "__main__":
    unittest.main()
