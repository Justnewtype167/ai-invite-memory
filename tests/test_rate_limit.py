# -*- coding: utf-8 -*-
"""Per-key write limiter: a retry loop must not hammer the sidecar."""
from __future__ import annotations

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aiinvite.serve import RateLimiter


class TestRateLimiter(unittest.TestCase):
    def test_window_fills_and_refills(self) -> None:
        clock = [1000.0]
        limiter = RateLimiter(3, clock=lambda: clock[0])
        self.assertEqual([limiter.allow("k") for _ in range(3)], [True, True, True])
        self.assertFalse(limiter.allow("k"))
        clock[0] += 61
        self.assertTrue(limiter.allow("k"))

    def test_buckets_are_independent(self) -> None:
        clock = [1000.0]
        limiter = RateLimiter(1, clock=lambda: clock[0])
        self.assertTrue(limiter.allow("a"))
        self.assertFalse(limiter.allow("a"))
        self.assertTrue(limiter.allow("b"))

    def test_zero_disables(self) -> None:
        limiter = RateLimiter(0)
        self.assertTrue(all(limiter.allow("k") for _ in range(500)))


if __name__ == "__main__":
    unittest.main()
