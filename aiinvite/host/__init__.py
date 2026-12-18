"""Reference host adapter: wire a chat front-end to the AI Invite kernel (M17).

A host keeps five calls: on_user, on_assistant, prompt_for, reply and stats.
Everything else -- identity, persona, memory and the actuation gate -- lives
in the packages below. The adapter never calls a model: the host owns that.

Budget rules (fixed after the M17 audit):

* ``budget`` is the budget for the WHOLE prompt, not just the memory block;
* the user input is truncated before any memory is dropped;
* an empty store degrades to rules + input instead of raising.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aiinvite.capsule import append_event, init_store, utc_now, verify_path
from aiinvite.chain import check_tail
from aiinvite.errors import E_ARG, AiInviteError
from aiinvite.kernel.cache import EvidenceCache
from aiinvite.kernel.compiler import compile_kernel
from aiinvite.kernel.incremental import compile_kernel_incremental
from aiinvite.kernel.errors import KernelError
from aiinvite.kernel.kernel import Policy
from aiinvite.persona import build_persona_view, derive_user_card
from aiinvite.persona.card_fold import CardState, fold_user_card
from aiinvite.persona.pins import derive_pins, render_pins
from aiinvite.persona.standing import render_standing
from aiinvite.recall.clue_store import ClueStore
from aiinvite.pcs.probes import load_rules_v2
from aiinvite.projection import emit as gate_emit
from aiinvite.projection.trace import Segment, Trace
from aiinvite.recall.affect import (
    derive_associations,
    derive_state,
    render_associations,
    render_state,
)
from aiinvite.recall.episodes import derive_episodes, render_episodes, select_episodes
from aiinvite.recall.errors import RecallError
from aiinvite.scaffold import is_scaffolding
from aiinvite.recall.index import build_index, index_status, update_index
from aiinvite.recall.stream import StreamSession
from aiinvite.recall.tokenizer import estimate_tokens

NEWLINE = chr(10)
RULE_HEADER = "## behavior rules"
CARD_HEADER = "## who you both are"
PIN_HEADER = "## never forget"
EPISODE_HEADER = "## moments you lived through"
STATE_HEADER = "## how things are with them right now"
NOTICE_HEADER = "## what I have noticed about them"
CONTEXT_HEADER = "## recent and recalled memory"
PERSONA_HEADER = "## persona"
INPUT_HEADER = "## this turn"
EMPTY_NOTE = "(no memory yet)"
MIN_CONTEXT = 256
INPUT_RESERVE = 64


class HostSession:
    """One conversation over one store; the kernel clock is evidence, not wall time."""

    def __init__(self, store, model, budget=4096, now=None, rewriter=None,
                 clue_caller=None):
        self.store = pathlib.Path(store)
        self.model = model
        self.budget = budget
        # ``now`` stays None unless a caller pins it. The kernel clock falls back
        # to the newest evidence stamp, so the identity (kid) never moves with the
        # wall clock: a store restored on another day keeps the same kid.
        self.now = now
        if not (self.store / "evidence").is_dir():
            init_store(self.store)
        # A torn tail must stop the next write, not corrupt the chain behind
        # a message that looked fine. O(one segment), so it runs on every open.
        check_tail(self.store)
        self._counter = {"turns": 0, "refused": 0, "prompts": 0}
        self._policy = Policy(now=self.now)
        self._rewriter = rewriter
        self._clues = ClueStore(self.store, caller=clue_caller)
        self.last_recalled = []
        self._view_cache = None
        self._episode_head = None
        self._episodes_cache: tuple = ()
        self._state_head = None
        self._state_cache = None
        self._assoc_head = None
        self._assoc_cache: tuple = ()
        # One user per process: parsed evidence can stay in memory between turns.
        self._evidence = EvidenceCache()
        self._card_cache: dict = {}
        # The card folds forward from the last turn; see persona/card_fold.
        self._card_state = CardState()

    # -- writes --------------------------------------------------------
    def on_user(self, text, t):
        """Append the user turn to evidence and return it."""
        event = append_event(self.store, "user", text, t)
        self._counter["turns"] += 1
        return event

    def on_assistant(self, text, t):
        """Append an assistant turn directly. Never use this for gated output.

        Kept for host-side imports and replays; every live reply must go
        through ``reply`` so the actuation gate runs.
        """
        append_event(self.store, "assistant", text, t)
        self._counter["turns"] += 1

    # -- read-only -----------------------------------------------------
    def _ensure_index(self):
        """Catch the derived index up; rebuild only when it cannot resume."""
        try:
            stale = index_status(self.store).stale
        except RecallError:
            build_index(self.store)
            return
        if not stale:
            return
        try:
            update_index(self.store)
        except RecallError:
            build_index(self.store)

    def _rules(self):
        rules = load_rules_v2()
        return RULE_HEADER + NEWLINE + NEWLINE.join("- " + r.text for r in rules)

    def _events(self):
        """Return every event, re-parsing only the bytes that changed."""
        return self._evidence.read(self.store)

    def _kernel(self, events=None):
        """Return the kernel, reusing the incremental snapshot when possible."""
        return compile_kernel_incremental(
            self.store, self._policy, events=self._events() if events is None else events
        )

    def pin(self, event_id):
        """Record a pin so this memory reaches every later prompt."""
        return self._write_pin(event_id, "pin")

    def unpin(self, event_id):
        """Record an unpin; the memory stops being forced into the prompt."""
        return self._write_pin(event_id, "unpin")

    def _write_pin(self, event_id, kind):
        """Accept an event id or an Event object; write the directive."""
        target = getattr(event_id, "id", event_id)
        target = getattr(target, "event_id", target)
        target = (target or "").strip()
        if not target:
            raise AiInviteError(E_ARG, "pin 需要一个事件 id")
        append_event(
            self.store,
            text=target,
            t=utc_now(),
            type="directive",
            kind=kind,
            target=target,
        )
        self._view_cache = None
        return target

    def learn_clues(self, limit=1):
        """Generate at most limit clue sets: pinned memories first, then newest."""
        try:
            events = self._events()
        except Exception:
            return 0
        pinned = derive_pins(events)
        by_id = {event.event_id: event for event in events}
        ordered = [by_id[pin.event_id] for pin in pinned if pin.event_id in by_id]
        seen = {event.event_id for event in ordered}
        ordered.extend(
            event for event in sorted(events, key=lambda item: item.event_id, reverse=True)
            if event.event_id not in seen
        )
        return self._clues.learn(ordered, limit=limit)

    def _pinned(self, events=None):
        """Return the unforgettable block for this turn, or an empty string."""
        try:
            pins = derive_pins(self._events() if events is None else events)
        except Exception:  # noqa: BLE001 - a broken pin must not kill the turn
            return ""
        body = render_pins(pins)
        return PIN_HEADER + NEWLINE + body if body else ""

    def _prompt_blocks(self, events=None):
        """Return (card, standing, persona, view); empty strings when unknown.

        The user card says who they are, the standing rules say what they asked
        for, the persona is what the companion has become. They come out of one
        kernel compile, which is why this is one method and not three.
        """
        try:
            events = self._events() if events is None else events
            kernel = self._kernel(events)
            cached = self._view_cache
            if cached is not None and cached[0] == kernel.head:
                view = cached[1]
            else:
                view = build_persona_view(
                    self.store,
                    kernel=kernel,
                    events=events,
                    policy=self._policy,
                    card_cache=self._card_cache,
                    user_card=self._fold_card(events),
                )
                self._view_cache = (kernel.head, view)
        except (KernelError, AiInviteError):
            return "", "", "", None
        card = ""
        if view.user_card is not None:
            body = view.user_card.text().strip()
            if body and body != "- none":
                card = CARD_HEADER + NEWLINE + body
        standing = render_standing(kernel.canon)
        persona = ""
        if view.self_md.strip():
            persona = PERSONA_HEADER + NEWLINE + view.self_md.strip()
        return card, standing, persona, view

    def _fold_card(self, events):
        """Fold the card forward from the last turn, O(delta) instead of O(n).

        A card bug must not kill a conversation, and the full derivation is the
        path this adapter shipped with, so it stays as the fallback.
        """
        try:
            card, self._card_state = fold_user_card(
                events, self._card_state, cache=self._card_cache
            )
            return card
        except Exception:  # noqa: BLE001 - fall back to the reference path
            self._card_state = CardState()
            return derive_user_card(events, cache=self._card_cache)

    def _fit_input(self, text, allowance):
        """Truncate the user input so it costs at most ``allowance`` tokens."""
        if allowance <= 0:
            return ""
        if estimate_tokens(text) <= allowance:
            return text
        keep = max(1, len(text) // 2)
        while keep > 1 and estimate_tokens(text[:keep]) > allowance:
            keep //= 2
        return text[:keep]

    def prompt_for(self, user_text):
        """Return the exact prompt this turn should send to the model."""
        if estimate_tokens(user_text) > self.budget - INPUT_RESERVE:
            user_text = self._fit_input(user_text, self.budget - INPUT_RESERVE)
        rules = self._rules()
        # One read per turn: the kernel, the card and the pins all want the
        # same evidence, and on a large store each rebuild is real work.
        try:
            events = self._events()
        except (KernelError, AiInviteError):
            events = []
        card, standing, persona, view = self._prompt_blocks(events)
        pinned = self._pinned(events)
        episodes = self._episodes(events, user_text)
        state_block = self._state_block(events)
        notice_block = self._notice(events)
        fixed = [rules]
        if card:
            fixed.append(card)
        if standing:
            fixed.append(standing)
        if pinned:
            # Pinned memories take their seat before retrieval competes.
            fixed.append(pinned)
        if episodes:
            fixed.append(episodes)
        if state_block:
            fixed.append(state_block)
        if notice_block:
            fixed.append(notice_block)
        if persona:
            fixed.append(persona)
        input_block = INPUT_HEADER + NEWLINE + user_text
        overhead = sum(estimate_tokens(part) for part in fixed) + estimate_tokens(input_block)
        room = self.budget - overhead
        context = ""
        self.last_recalled = []
        if view is not None and room >= MIN_CONTEXT:
            try:
                self._ensure_index()
                session = StreamSession(self.store, room, now=self.now or utc_now())
                assembled = session.context(
                    user_text,
                    rewriter=self._rewriter,
                    clues=self._clues.pairs(),
                )
                # Injected app prompts are not the user's words: keep them out
                # of the recall block even if they are still in the index.
                lines = [
                    item.text for item in assembled.items
                    if getattr(item, "text", "") and not is_scaffolding(item.text)
                ]
                self.last_recalled = list(lines)
                if lines:
                    context = CONTEXT_HEADER + NEWLINE + NEWLINE.join(lines)
            except (RecallError, KernelError, AiInviteError):
                context = ""
        pieces = [rules]
        if card:
            pieces.append(card)
        if standing:
            pieces.append(standing)
        if pinned:
            pieces.append(pinned)
        if episodes:
            pieces.append(episodes)
        if state_block:
            pieces.append(state_block)
        if notice_block:
            pieces.append(notice_block)
        if context:
            pieces.append(context)
        elif view is not None:
            pieces.append(CONTEXT_HEADER + NEWLINE + EMPTY_NOTE)
        if persona:
            pieces.append(persona)
        pieces.append(input_block)
        prompt = (NEWLINE * 2).join(pieces)
        if estimate_tokens(prompt) > self.budget:
            prompt = self._shrink(prompt, user_text)
        self._counter["prompts"] += 1
        return prompt

    def _episodes(self, events, user_text):
        """Return the episodes block for this turn, or "" when nothing matches.

        Episodes are re-derived only when the evidence head moves; the query
        decides which of them (if any) reach the prompt. A broken projection
        must never cost a turn, so failures degrade to an empty block.
        """
        try:
            head = events[-1].event_id if events else ""
            if self._episode_head != head:
                self._episodes_cache = derive_episodes(events)
                self._episode_head = head
            chosen = select_episodes(self._episodes_cache, user_text)
            body = render_episodes(chosen)
            return EPISODE_HEADER + NEWLINE + body if body else ""
        except Exception:  # noqa: BLE001 - a broken episode must not kill the turn
            return ""

    def _state_block(self, events):
        """Return the live-state block, or "" when there is no signal."""
        try:
            head = events[-1].event_id if events else ""
            if self._state_head != head:
                self._state_cache = derive_state(events)
                self._state_head = head
            body = render_state(self._state_cache)
            return STATE_HEADER + NEWLINE + body if body else ""
        except Exception:  # noqa: BLE001 - a broken state must not kill the turn
            return ""

    def _notice(self, events):
        """Return the word-pattern block, or "" when nothing is solid enough."""
        try:
            head = events[-1].event_id if events else ""
            if self._assoc_head != head:
                self._assoc_cache = derive_associations(events)
                self._assoc_head = head
            body = render_associations(self._assoc_cache)
            return NOTICE_HEADER + NEWLINE + body if body else ""
        except Exception:  # noqa: BLE001 - a broken notice must not kill the turn
            return ""

    def _shrink(self, prompt, user_text):
        """Last resort: drop the context block and the card, keep the pins.

        The pins are the point of the layer: under pressure everything else
        shrinks first.
        """
        rules = self._rules()
        pinned = self._pinned()
        room = (
            self.budget - estimate_tokens(rules) - estimate_tokens(pinned)
            - INPUT_RESERVE
        )
        text = self._fit_input(user_text, max(1, room))
        pieces = [rules]
        if pinned:
            pieces.append(pinned)
        pieces.append(INPUT_HEADER + NEWLINE + text)
        return (NEWLINE * 2).join(pieces)

    def stats(self):
        """Return the counters this session has accumulated."""
        return dict(self._counter)

    # -- gated write ---------------------------------------------------
    def reply(self, text, t):
        """Gate the reply, then either record it or record the refusal."""
        kernel = self._kernel()
        trace = Trace(
            kid=kernel.kid,
            projector="text_v1",
            segments=(Segment(kind="text", value=text, dur_ms=None),),
        )

        def sink(_trace):
            append_event(self.store, "assistant", text, t)
            self._counter["turns"] += 1

        verdict = gate_emit(trace, kernel, sink, store=self.store, mode="text", t=t)
        if not verdict.allowed:
            self._counter["refused"] += 1
        return verdict


def _demo(store, say, model):
    session = HostSession(store, model)
    session.on_user(say, utc_now())
    print(session.prompt_for(say))
    print()
    print("--- stats ---")
    print(session.stats())
    verify_path(store)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="host_adapter")
    parser.add_argument("--store", required=True)
    parser.add_argument("--say", default="")
    parser.add_argument("--model", default="qwen3.5:9b")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.dry_run:
        parser.error("only --dry-run is implemented; the host owns model calls")
    return _demo(pathlib.Path(args.store), args.say or "hello", args.model)


if __name__ == "__main__":
    raise SystemExit(main())
