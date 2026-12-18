"""User card: mechanically derived user facts, pinned in context (M16).

Every non-empty entry points at the kernel event it came from. Fields with
no evidence stay empty; nothing is guessed and nothing is defaulted.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from aiinvite.kernel.compiler import core_events
from aiinvite.scaffold import is_scaffolding
from aiinvite.kernel.kernel import EvidenceEvent
from aiinvite.cn.kinship import lexicon_terms
from aiinvite.recall.assemble import Context, ContextItem
from aiinvite.recall.index import is_promise
from aiinvite.recall.tokenizer import estimate_tokens

from aiinvite.persona.errors import (
    E_PERSONA_BUDGET,
    E_PERSONA_INPUT,
    E_PERSONA_IO,
    PersonaError,
)

CARD_BUDGET = 400
ONGOING_LIMIT = 3
NAME_LIMIT = 4
TEXT_LIMIT = 20
DONE_MARKERS = ("已完成", "已办", "做到了")
DEFAULT_RULES_PATH = Path(__file__).resolve().parent / "data" / "user_card_rules.json"
PINNED_ID = "user_card"
PINNED_SLOT = "pinned"
CLAUSE_SPLIT = re.compile(r"[，。！？,.!?；;]")

# "叫我X" reads two ways: X is how you address me, or X is what you want me to
# do ("叫我早起" = wake me early). A command must never become a name. Three
# signals, none of them a name dictionary: a closed list of the everyday
# wake/eat/sleep/commute commands, a morning/evening adverb prefix, and a
# frequency or reminder cue right before the verb.
COMMAND_ACTIONS = (
    "\u65e9\u8d77", "\u8d77\u5e8a", "\u8d77\u6765", "\u5403\u996d",
    "\u7761\u89c9", "\u56de\u5bb6", "\u51fa\u95e8", "\u4e0a\u73ed",
    "\u4e0b\u73ed", "\u4e0a\u5b66", "\u653e\u5b66", "\u559d\u6c34",
    "\u5403\u836f", "\u4f11\u606f", "\u52a0\u6cb9", "\u8fc7\u6765",
    "\u522b\u8fdf\u5230", "\u65e9\u70b9\u7761",
)  # 早起 起床 起来 吃饭 睡觉 回家 出门 上班 下班 上学 放学 喝水 吃药 休息 加油 过来 别迟到 早点睡
TIME_PREFIXES = ("\u65e9", "\u665a", "\u5feb", "\u6162", "\u591a", "\u5c11")  # 早 晚 快 慢 多 少
COMMAND_CUES = (
    "\u6bcf\u5929", "\u5929\u5929", "\u8bb0\u5f97", "\u522b\u5fd8\u4e86",
    "\u522b\u5fd8\u8bb0", "\u6309\u65f6", "\u51c6\u65f6", "\u5fc5\u987b",
    "\u4e00\u4f1a\u513f", "\u7b49\u4e0b", "\u73b0\u5728",
)  # 每天 天天 记得 别忘了 别忘记 按时 准时 必须 一会儿 等下 现在
NAME_FRAMES = ("\u5c31\u597d", "\u5c31\u884c", "\u597d\u4e86", "\u4e5f\u53ef\u4ee5")  # 就好 就行 好了 也可以


@dataclass(frozen=True)
class UserCard:
    """A traceable user card; every entry carries an evidence id."""

    address: dict[str, object]
    people: tuple[dict[str, str], ...]
    taboos: tuple[dict[str, str], ...]
    promises: tuple[dict[str, str], ...]
    ongoing: tuple[dict[str, str], ...]
    prefs: dict[str, tuple[dict[str, str], ...]]

    def to_payload(self) -> dict[str, object]:
        """Return the JSON-ready card, empty fields included."""
        return {
            "address": dict(self.address),
            "people": [dict(item) for item in self.people],
            "taboos": [dict(item) for item in self.taboos],
            "promises": [dict(item) for item in self.promises],
            "ongoing": [dict(item) for item in self.ongoing],
            "prefs": {
                "like": [dict(item) for item in self.prefs["like"]],
                "dislike": [dict(item) for item in self.prefs["dislike"]],
            },
        }

    def text(self) -> str:
        """Render the card, trimming the lowest-priority tail until <=400.

        The trim order is fixed, and every extra drop only shortens the text,
        so the smallest fitting trim is found by binary search instead of
        re-rendering once per dropped entry -- a long history could otherwise
        turn this into thousands of renders per turn.
        """
        data = self.to_payload()
        rendered = _render(data)
        if len(rendered) <= CARD_BUDGET:
            return rendered
        total = _drop_count(data)
        if len(_render(_truncated(data, total))) > CARD_BUDGET:
            raise PersonaError(E_PERSONA_BUDGET, f"用户卡无法压到 {CARD_BUDGET} 字符")
        low, high = 1, total
        while low < high:
            middle = (low + high) // 2
            if len(_render(_truncated(data, middle))) <= CARD_BUDGET:
                high = middle
            else:
                low = middle + 1
        return _render(_truncated(data, low))


def load_rules(path: Path | None = None) -> dict[str, object]:
    """Load and compile the derivation rules; code stays ASCII."""
    target = path if path is not None else DEFAULT_RULES_PATH
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PersonaError(E_PERSONA_IO, f"无法读取用户卡规则：{target}") from exc
    except json.JSONDecodeError as exc:
        raise PersonaError(E_PERSONA_IO, f"用户卡规则不是合法 JSON：{target}") from exc
    if not isinstance(payload, dict):
        raise PersonaError(E_PERSONA_IO, "用户卡规则必须是对象")
    address = payload.get("address")
    prefs = payload.get("prefs")
    if not isinstance(address, dict) or not isinstance(prefs, dict):
        raise PersonaError(E_PERSONA_IO, "用户卡规则缺少 address / prefs")
    return payload


def derive_user_card(
    events: list[EvidenceEvent],
    rules: dict[str, object] | None = None,
    cache: dict | None = None,
) -> UserCard:
    """Derive the user card from the kernel events only.

    Persona events are filtered out first, so a trait or a previous user-card
    proposal can never become a user fact.
    """
    table = rules if rules is not None else load_rules()
    # The model's own words must never shape the user card: a reply such as
    # "why do you not want me to call you baby?" would otherwise add a taboo.
    core = [
        event for event in core_events(events)
        if event.role != "assistant" and not is_scaffolding(event.text)
    ]
    address = _derive_address(core, table, cache)
    people = _derive_people(core)
    taboos = tuple(
        {"text": event.text, "evidence": event.event_id}
        for event in core
        if event.type == "directive" and event.kind == "lock"
    )
    promises = _derive_promises(core)
    ongoing = tuple(
        {"text": event.text, "evidence": event.event_id}
        for event in core if event.type == "milestone"
    )[-ONGOING_LIMIT:]
    prefs = _derive_prefs(core, table, cache)
    return UserCard(address, people, taboos, promises, ongoing, prefs)


def _derive_address(
    core: list[EvidenceEvent],
    table: dict[str, object],
    cache: dict | None = None,
) -> dict[str, object]:
    address = table.get("address")
    assert isinstance(address, dict)
    raw_negations = address.get("negations", [])
    negations = tuple(str(word) for word in raw_negations) if isinstance(
        raw_negations, list
    ) else ()
    raw_suffixes = address.get("suffixes", [])
    suffixes = tuple(str(word) for word in raw_suffixes) if isinstance(
        raw_suffixes, list
    ) else ()
    raw_aliases = address.get("aliases", [])
    aliases: tuple[tuple[str, str], ...] = ()
    if isinstance(raw_aliases, list):
        aliases = tuple(
            (str(item[0]), str(item[1]))
            for item in raw_aliases
            if isinstance(item, list) and len(item) == 2
            and str(item[0]) and str(item[1])
        )
    call, call_evidence, never = _derive_call(
        core, str(address.get("call", "")), negations, suffixes, aliases, cache
    )
    self_name = _last_match(core, str(address.get("self", "")))
    payload: dict[str, object] = {
        "call": call,
        "self": self_name[0],
        "never": never,
    }
    if call:
        payload["call_evidence"] = call_evidence
    if self_name[0]:
        payload["self_evidence"] = self_name[1]
    return payload


def _derive_call(
    core: list[EvidenceEvent],
    pattern: str,
    negations: tuple[str, ...],
    suffixes: tuple[str, ...],
    aliases: tuple[tuple[str, str], ...],
    cache: dict | None = None,
) -> tuple[str, str, list[dict[str, str]]]:
    """Split address directives into call and taboo; a taboo always wins.

    Negation is decided per clause, not by a prefix token: any clause that
    contains one of the configured negation words turns its "叫X" match into a
    taboo, whatever the surface form is. Before matching, synonyms such as
    "我叫X", "名字是X" and "名字：X" are rewritten into the "叫我X" surface
    form, so group(1) stays the pronoun and group(2) stays the name. A clause
    with no negation can only set the call when "叫我X" is not preceded by a
    kinship term; "我妈叫我回家" is someone else calling, not an address. A
    clause that asks to be woken, fed or reminded ("叫我早起") is an
    instruction, not a name, and is skipped by _is_command.
    Trailing tails such as "就好" are removed before the name is compared.
    After scanning, a call that equals a taboo is dropped.
    """
    call = ""
    evidence = ""
    never: list[dict[str, str]] = []
    seen: set[str] = set()
    if not pattern:
        return call, evidence, never
    rule_key = "|".join((pattern, ",".join(negations), ",".join(suffixes),
                          ";".join(a + ">" + b for a, b in aliases)))
    for event in core:
        for name, negative in _scan_address(
            event, pattern, negations, suffixes, aliases, cache, rule_key
        ):
            if negative:
                if name not in seen:
                    seen.add(name)
                    never.append({"text": name, "evidence": event.event_id})
            elif name not in seen:
                # A later match equal to a taboo must not wipe an earlier
                # good name ("叫我一声宝贝" after "叫我老周").
                call = name
                evidence = event.event_id
    if call and call in seen:
        call = ""
        evidence = ""
    return call, evidence, never


def _scan_address(
    event: EvidenceEvent,
    pattern: str,
    negations: tuple[str, ...],
    suffixes: tuple[str, ...],
    aliases: tuple[tuple[str, str], ...],
    cache: dict | None = None,
    rule_key: str | None = None,
) -> list[tuple[str, bool]]:
    """Return (name, is_taboo) for one event, memoised when a cache is given.

    The scan is pure: same text and rules always give the same pairs, so the
    card can be rebuilt from memory without touching the regexes again.
    """
    ready = cache is not None and rule_key is not None
    if ready:
        if cache.get(MEMO_RULE) != rule_key:
            cache.clear()
            cache[MEMO_RULE] = rule_key
        # Key on the text, not the id: findings are a pure function of text, and
        # different stores reuse the same event ids.
        hit = cache.get(event.text)
        if hit is not None:
            return hit
    found: list[tuple[str, bool]] = []
    for clause in CLAUSE_SPLIT.split(event.text):
        if not clause:
            continue
        normalized = _normalize_clause(clause, aliases)
        negative = _has_negation(clause, negations)
        if _is_question(clause):
            continue
        for match in re.finditer(pattern, normalized):
            pronoun = (match.group(1) or "").strip()
            name = _trim_quantifiers(_trim_suffixes(match.group(2).strip(), suffixes))
            if not name or _is_interrogative(name):
                continue
            if not negative and (
                not pronoun or _has_kinship_prefix(normalized[: match.start()])
            ):
                continue
            before = normalized[: match.start()]
            after = (match.group(2).strip() + normalized[match.end():])[:8]
            if _is_command(name, before, after):
                continue
            if not _is_addressable(name):
                continue
            found.append((name, negative))
    if ready:
        cache[event.text] = found
    return found

def _has_negation(clause: str, negations: tuple[str, ...]) -> bool:
    """Return whether the clause carries a prohibition, ignoring 别的/特别."""
    for word in negations:
        if not word or word not in clause:
            continue
        if word != "别":
            return True
        index = clause.find("别")
        while index >= 0:
            if clause[index:index + 2] not in NEGATION_COMPOUNDS:
                return True
            index = clause.find("别", index + 1)
    return False


def _clean_pref(value: str) -> str:
    """Drop sentence tails and pronouns from a preference capture."""
    text = (value or "").strip()
    while len(text) > 1 and text[-1] in PREF_TAILS:
        text = text[:-1].strip()
    if not text or text in PREF_PRONOUNS:
        return ""
    return text[:TEXT_LIMIT]

def _normalize_clause(
    clause: str, aliases: tuple[tuple[str, str], ...]
) -> str:
    """Rewrite self-introduction synonyms into the "叫我X" surface form."""
    normalized = clause
    for source, target in aliases:
        normalized = normalized.replace(source, target)
    return normalized


def _has_kinship_prefix(prefix: str) -> bool:
    """Return whether a kinship term precedes "叫我", e.g. 我妈叫我回家."""
    return any(term in prefix for term in lexicon_terms())


MEMO_RULE = "__rule__"

INTERROGATIVES = ("\u4ec0\u4e48", "\u8c01", "\u5565", "\u54ea", "\u600e\u4e48")  # 什么 谁 啥 哪 怎么
QUESTION_TAILS = ("\u5417", "\u5462", "\u4e48")  # 吗 呢 么
QUANTIFIER_PREFIXES = ("\u4e00\u58f0", "\u4e00\u53e5", "\u4e00\u4e2a", "\u4e00\u4e0b",
                       "\u4e00\u56de", "\u4e00\u904d", "\u51e0\u58f0")  # 一声 一句 一个 一下 一回 一遍 几声



ADDRESS_MAX_CHARS = 4

# 「别的 / 别人 / 特别」里的「别」不是否定。「别的什么你叫得出口」曾被当成
# 忌称来源，抽出「得出口」。
NEGATION_COMPOUNDS = ("别的", "别人", "别处", "别样", "特别", "分别", "区别",
                      "差别", "告别", "类别", "级别")
PREF_TAILS = ("了", "的", "吧", "啊", "呢", "吗", "呀", "哦")
PREF_PRONOUNS = ("你", "我", "他", "她", "它", "您")
ADDRESS_STOP_PREFIXES = ("\u4e86", "\u7684", "\u5427", "\u554a", "\u5462", "\u5417", "\u561b", "\u5440", "\u54e6", "\u54c8")  # 了 的 吧 啊 呢 吗 嘛 呀 哦 哈


def _is_addressable(name: str) -> bool:
    """Return whether the capture can be a form of address at all.

    "那以后就这样叫了啊不许反悔" matched 叫(我)? as "了啊不许反悔": the capture
    starts with the particle 了 and runs six characters, so it is the tail of a
    sentence, not a name. A name is short and does not start with a particle.
    """
    if not name or len(name) > ADDRESS_MAX_CHARS:
        return False
    return not name.startswith(ADDRESS_STOP_PREFIXES)

def _is_command(name: str, before: str, after: str) -> bool:
    """Return whether "叫我X" is an instruction rather than a form of address.

    "叫我早起" asks to be woken early; it is not a nickname. The cues are
    positional: a frequency or reminder word sits right before the verb, or the
    verb starts with a morning/evening adverb, or it is one of the everyday
    commands people actually say. A naming tail ("叫我早起就好") overrides the
    frequency cue, because that tail only makes sense as a name.
    """
    if name in COMMAND_ACTIONS:
        return True
    if len(name) <= 3 and name[:1] in TIME_PREFIXES:
        return True
    if any(cue in before[-6:] for cue in COMMAND_CUES):
        return not any(frame in after for frame in NAME_FRAMES)
    return False


def _trim_quantifiers(name: str) -> str:
    """Drop a leading measure word: "一声宝贝" is "宝贝" said once."""
    for prefix in QUANTIFIER_PREFIXES:
        if name.startswith(prefix) and len(name) > len(prefix):
            return name[len(prefix):].strip()
    return name


def _is_question(clause: str) -> bool:
    """Return whether the clause asks something rather than states an address."""
    stripped = clause.strip().rstrip("\u3002\uff01\uff1f")
    return stripped.endswith(QUESTION_TAILS) or "\u5417" in stripped  # 吗


def _is_interrogative(name: str) -> bool:
    """Return whether the captured text is a question word rather than a name."""
    return any(word in name for word in INTERROGATIVES)


def _trim_suffixes(name: str, suffixes: tuple[str, ...]) -> str:
    """Strip hesitation tails ("就好", "吧", ...) so only the name is left."""
    trimmed = name
    changed = True
    while changed:
        changed = False
        for suffix in suffixes:
            if suffix and trimmed.endswith(suffix) and len(trimmed) > len(suffix):
                trimmed = trimmed[: -len(suffix)].strip()
                changed = True
    return trimmed


def _last_match(
    core: list[EvidenceEvent], pattern: str
) -> tuple[str, str]:
    value = ""
    evidence = ""
    if not pattern:
        return value, evidence
    for event in core:
        for match in re.finditer(pattern, event.text):
            candidate = match.group(1).strip()
            if candidate:
                value = candidate
                evidence = event.event_id
    return value, evidence


def _derive_people(core: list[EvidenceEvent]) -> tuple[dict[str, str], ...]:
    terms = sorted(lexicon_terms(), key=lambda term: (-len(term), term))
    pattern = re.compile(
        "(" + "|".join(re.escape(term) for term in terms)
        + r")叫([^，。！？,.!?]{1,%d})" % NAME_LIMIT
    )
    people: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for event in core:
        for match in pattern.finditer(event.text):
            relation = match.group(1)
            name = match.group(2).strip()
            key = (relation, name)
            if key in seen:
                continue
            seen.add(key)
            people.append({
                "relation": relation,
                "name": name,
                "evidence": event.event_id,
            })
    return tuple(people)


def _derive_promises(core: list[EvidenceEvent]) -> tuple[dict[str, str], ...]:
    promises: list[dict[str, str]] = []
    for event in core:
        if event.type != "turn" or not is_promise(event.text):
            continue
        if _promise_done(event, core):
            continue
        promises.append({
            "text": event.text,
            "since": event.stamp[:10],
            "evidence": event.event_id,
        })
    return tuple(promises)


def _promise_done(event: EvidenceEvent, core: list[EvidenceEvent]) -> bool:
    return any(
        marker in later.text
        for later in core if later.event_id > event.event_id
        for marker in DONE_MARKERS
    )


def _scan_prefs(
    event: EvidenceEvent,
    patterns: list,
    cache: dict | None = None,
    rule_key: str | None = None,
) -> list[str]:
    """Return the preference values in one event, memoised like the address scan."""
    ready = cache is not None and rule_key is not None
    if ready:
        bucket = cache.setdefault("prefs", {})
        if bucket.get(MEMO_RULE) != rule_key:
            bucket.clear()
            bucket[MEMO_RULE] = rule_key
        hit = bucket.get(event.text)
        if hit is not None:
            return hit
    found: list[str] = []
    for pattern in patterns:
        for match in re.finditer(str(pattern), event.text):
            value = _clean_pref(match.group(1))
            if value:
                found.append(value)
    if ready:
        bucket[event.text] = found
    return found

def _derive_prefs(
    core: list[EvidenceEvent],
    table: dict[str, object],
    cache: dict | None = None,
) -> dict[str, tuple[dict[str, str], ...]]:
    prefs = table.get("prefs")
    assert isinstance(prefs, dict)
    output: dict[str, tuple[dict[str, str], ...]] = {}
    for key in ("like", "dislike"):
        patterns = prefs.get(key)
        if not isinstance(patterns, list):
            raise PersonaError(E_PERSONA_INPUT, f"用户卡规则 prefs.{key} 非法")
        found: list[dict[str, str]] = []
        seen: set[str] = set()
        rule_key = key + "|" + "|".join(str(pattern) for pattern in patterns)
        for event in core:
            for value in _scan_prefs(event, patterns, cache, rule_key):
                if not value or value in seen:
                    continue
                seen.add(value)
                found.append({"text": value, "evidence": event.event_id})
        output[key] = tuple(found)
    return output


def _render(data: dict[str, object]) -> str:
    lines: list[str] = []
    address = data["address"]
    assert isinstance(address, dict)
    lead: list[str] = []
    if address.get("call"):
        lead.append(f"称呼：{address['call']}")
    if address.get("self"):
        lead.append(f"自称：{address['self']}")
    if lead:
        lines.append("；".join(lead))
    never = address.get("never")
    assert isinstance(never, list)
    if never:
        lines.append("忌称：" + "、".join(str(item["text"]) for item in never))
    for key, label in (
        ("taboos", "忌讳"),
        ("people", "人物"),
        ("promises", "承诺"),
        ("ongoing", "近况"),
    ):
        items = data[key]
        assert isinstance(items, list)
        if not items:
            continue
        parts: list[str] = []
        for item in items:
            if key == "people":
                relation = str(item["relation"])
                name = str(item.get("name", ""))
                parts.append(f"{relation} {name}".strip())
            elif key == "promises":
                parts.append(f"{item['text']}（自 {item['since']}）")
            else:
                parts.append(str(item["text"]))
        lines.append(f"{label}：" + "；".join(parts))
    prefs = data["prefs"]
    assert isinstance(prefs, dict)
    likes = [str(item["text"]) for item in prefs["like"]]
    dislikes = [str(item["text"]) for item in prefs["dislike"]]
    if likes or dislikes:
        parts = []
        if likes:
            parts.append("喜欢 " + "、".join(likes))
        if dislikes:
            parts.append("不喜欢 " + "、".join(dislikes))
        lines.append("偏好：" + "；".join(parts))
    return "\n".join(lines)


# The trim order, cheapest to keep first: dislikes go before likes, and the
# name goes last of all.
DROP_ORDER = (
    ("prefs", "dislike"),
    ("prefs", "like"),
    ("ongoing", None),
    ("promises", None),
    ("people", None),
    ("taboos", None),
    ("never", None),
    ("self", None),
    ("call", None),
)


def _drop_count(data: dict[str, object]) -> int:
    """How many entries the trim removes before the card is empty."""
    total = 0
    for section, key in DROP_ORDER:
        if section == "prefs":
            prefs = data["prefs"]
            assert isinstance(prefs, dict)
            total += len(prefs[key])
        elif section == "never":
            never = data["address"].get("never") or []
            assert isinstance(never, list)
            total += len(never)
        elif section in ("self", "call"):
            total += 1 if data["address"].get(section) else 0
        else:
            items = data[section]
            assert isinstance(items, list)
            total += len(items)
    return total


def _take(items: list, drops: int) -> tuple[list, int]:
    """Drop from the end, as the trim does; return the rest and the leftover."""
    if drops <= 0:
        return list(items), 0
    if drops >= len(items):
        return [], drops - len(items)
    return list(items[: len(items) - drops]), 0


def _truncated(data: dict[str, object], drops: int) -> dict[str, object]:
    """Return the card after the first N entries are trimmed.

    The original is left untouched: the caller may probe several depths.
    """
    address = data["address"]
    prefs = data["prefs"]
    assert isinstance(address, dict) and isinstance(prefs, dict)
    out: dict[str, object] = {
        "address": dict(address),
        "people": list(data["people"]),
        "taboos": list(data["taboos"]),
        "promises": list(data["promises"]),
        "ongoing": list(data["ongoing"]),
        "prefs": {"like": list(prefs["like"]), "dislike": list(prefs["dislike"])},
    }
    out_prefs = out["prefs"]
    assert isinstance(out_prefs, dict)
    rest = drops
    for key in ("dislike", "like"):
        out_prefs[key], rest = _take(out_prefs[key], rest)
    for key in ("ongoing", "promises", "people", "taboos"):
        items = out[key]
        assert isinstance(items, list)
        out[key], rest = _take(items, rest)
    out_address = out["address"]
    assert isinstance(out_address, dict)
    never = out_address.get("never") or []
    assert isinstance(never, list)
    out_address["never"], rest = _take(never, rest)
    if rest and out_address.get("self"):
        out_address.pop("self", None)
        out_address.pop("self_evidence", None)
        rest -= 1
    if rest and out_address.get("call"):
        out_address.pop("call", None)
        out_address.pop("call_evidence", None)
        rest -= 1
    return out


def pin_user_card(
    context: Context, card: UserCard, budget: int = 4096
) -> Context:
    """Put the user card first in the context and keep it there.

    The card is never evicted; when the card is larger than the whole budget
    the call fails instead of silently returning an unfaithful context.
    """
    text = card.text()
    tokens = estimate_tokens(text)
    if tokens > budget:
        raise PersonaError(
            E_PERSONA_BUDGET, f"用户卡需要 {tokens} tokens，超过预算 {budget}"
        )
    items = list(context.items)
    total = sum(item.tokens for item in items) + tokens
    while total > budget and items:
        total -= items.pop().tokens
    if total > budget:
        raise PersonaError(E_PERSONA_BUDGET, "用户卡无法装入预算")
    item = ContextItem(PINNED_ID, PINNED_SLOT, tokens, text)
    return Context(total, (item,) + tuple(items), context.candidates)
