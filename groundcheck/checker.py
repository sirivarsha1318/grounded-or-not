"""Grounded-or-not: decide which claims in an answer a reference document supports.

The whole thing is deterministic and stdlib-only. The idea is small on purpose:

  1. Split the answer into claims (roughly, sentences).
  2. Split the reference into sentences and weight words by how rare they are
     in that document (a tiny IDF).
  3. For each claim, find the reference sentence (or pair of sentences) that
     covers the most of the claim's weighted content words.
  4. Turn that coverage number into a verdict, with two overrides that catch
     the cases coverage alone gets backwards:
       - polarity flip  ("can be returned" vs "cannot be returned")
       - number clash   ("within 60 days" vs "within 30 days")

What it is NOT: it has no model of meaning. Two sentences that use the same
words in a different arrangement score the same. See NOTES.md.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Sequence, Set, Tuple

# --------------------------------------------------------------------------
# Verdicts
# --------------------------------------------------------------------------

SUPPORTED = "SUPPORTED"
PARTIAL = "PARTIAL"
NOT_SUPPORTED = "NOT_SUPPORTED"
CONTRADICTED = "CONTRADICTED"

# --------------------------------------------------------------------------
# Tuning knobs, all in one place so they are easy to argue with
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Config:
    supported_at: float = 0.75  # coverage at or above this -> SUPPORTED
    partial_at: float = 0.40  # coverage at or above this -> PARTIAL
    show_evidence_at: float = 0.25  # below this the "best" match is noise, so
    #                                 don't quote it as if it were evidence
    ungrounded_at: float = 0.40  # no claim reaches this -> warn that the whole
    #                              answer is ungrounded
    contradiction_floor: float = 0.50  # need this much overlap before calling
    #                                    something a contradiction rather than
    #                                    an unrelated sentence
    max_evidence_sentences: int = 2  # how many reference sentences may be
    #                                  stitched together as evidence
    evidence_seed: float = 0.30  # don't stitch unless one sentence already
    #                              carries this much of the claim
    omission_at: float = 0.50  # salient reference facts covered below this
    #                            are reported as left out
    min_claim_tokens: int = 2  # ignore fragments like "Returns."
    # Switches for the three checks layered on top of raw word overlap. Turning
    # all three off gives the overlap-only baseline that eval/ measures against,
    # so we can see whether they actually earn their place.
    use_number_check: bool = True
    use_polarity_check: bool = True
    use_elsewhere_check: bool = True


DEFAULT_CONFIG = Config()

# --------------------------------------------------------------------------
# Text handling
# --------------------------------------------------------------------------

# Words dropped before scoring. Negators live here too: polarity is handled
# separately, and leaving "not" in would quietly reward a claim for disagreeing
# with the document. Quantifiers (all, any, only, every, always) are kept on
# purpose - they are exactly where an answer tends to over-reach.
STOPWORDS = frozenset(
    """
a an the and or but if then so of to in on at for from by with as is are was were be been
being it its this that these those we you your our us they them their i he she his her
will would shall should may might must do does did have has had there here also into out
up down about over under after before when while which who whom what how very just
no not never cannot cant wont dont doesnt isnt arent none neither nor without nothing
like else such same other another thing anything something
""".split()
)

NEGATION_PATTERNS = [
    r"\bnot\b",
    r"\bno\b",
    r"\bnever\b",
    r"\bcannot\b",
    r"\bcan'?t\b",
    r"\bwon'?t\b",
    r"\bdon'?t\b",
    r"\bdoesn'?t\b",
    r"\bisn'?t\b",
    r"\baren'?t\b",
    r"\bwithout\b",
    r"\bneither\b",
    r"\bnor\b",
    r"\bnone\b",
    r"\bnothing\b",
    r"\bexcept\b",
    r"\bexclude[sd]?\b",
    r"\bineligible\b",
    r"\bunable\b",
    r"\bnon-\w+",
]
_NEGATION_RE = re.compile("|".join(NEGATION_PATTERNS), re.IGNORECASE)

# Words that mark a reference sentence as carrying an obligation or a limit.
# Used only by the (optional) "what did the answer leave out" check.
_SALIENT_RE = re.compile(
    r"\b(must|required?|shall|only|cannot|can'?t|may not|no later than|within)\b",
    re.IGNORECASE,
)

_TOKEN_RE = re.compile(r"\$?\d+(?:[.,]\d+)?%?|[a-z][a-z'\-]*")
_NUMERIC_RE = re.compile(r"\d")
_LIST_PREFIX_RE = re.compile(r"^\s*(?:\d+[.)]|[-*\u2022])\s*")
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _stem(word: str) -> str:
    """A crude, consistent stemmer. It does not have to be right, only to make
    the same decision on both sides of a comparison."""
    w = word.strip("'-")
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
    if len(w) > 3 and w.endswith("e"):
        w = w[:-1]
    if len(w) > 3 and w[-1] == w[-2] and w[-1].isalpha():
        w = w[:-1]
    return w


def tokenize(text: str, aliases: Dict[str, str] | None = None) -> List[str]:
    """Lowercase -> expand aliases -> split -> drop stopwords -> stem."""
    lowered = text.lower()
    for source, target in (aliases or {}).items():
        lowered = re.sub(rf"\b{re.escape(source.lower())}\b", target.lower(), lowered)
    out: List[str] = []
    for raw in _TOKEN_RE.findall(lowered):
        raw = raw.replace(",", "")
        if _NUMERIC_RE.search(raw):
            out.append(raw)  # numbers are never stemmed or dropped
            continue
        if raw in STOPWORDS:
            continue
        stemmed = _stem(raw)
        if stemmed:
            out.append(stemmed)
    return out


def split_sentences(text: str) -> List[str]:
    sentences: List[str] = []
    for line in text.splitlines():
        line = _LIST_PREFIX_RE.sub("", line).strip()
        if not line:
            continue
        for part in _SENT_SPLIT_RE.split(line):
            part = part.strip()
            if part:
                sentences.append(part)
    return sentences


def is_negative(text: str) -> bool:
    return bool(_NEGATION_RE.search(text))


def numbers_with_units(tokens: Sequence[str]) -> List[Tuple[str, str]]:
    """[("30", "day"), ("5", "business")] - a number paired with the word that
    follows it, which is a cheap stand-in for "what the number counts"."""
    pairs = []
    for i, token in enumerate(tokens):
        if _NUMERIC_RE.search(token):
            unit = tokens[i + 1] if i + 1 < len(tokens) else ""
            pairs.append((token, unit))
    return pairs


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------


@dataclass
class Sentence:
    text: str
    tokens: List[str] = field(default_factory=list)

    @property
    def token_set(self) -> Set[str]:
        return set(self.tokens)


def build_idf(sentences: Sequence[Sentence]) -> Dict[str, float]:
    """Rare words in this document count for more. Smoothed so a one-sentence
    document does not blow up."""
    n = max(len(sentences), 1)
    counts: Dict[str, int] = {}
    for sentence in sentences:
        for token in sentence.token_set:
            counts[token] = counts.get(token, 0) + 1
    return {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in counts.items()}


def _weight(token: str, idf: Dict[str, float], default: float) -> float:
    base = idf.get(token, default)
    # A number the document never mentions is the single loudest signal that
    # an answer invented something, so give unseen numbers extra weight.
    if _NUMERIC_RE.search(token) and token not in idf:
        base *= 1.5
    return base


def coverage(claim_tokens: Sequence[str], evidence: Set[str], idf: Dict[str, float]) -> float:
    """Fraction of the claim's weighted content that appears in the evidence."""
    unique = set(claim_tokens)
    if not unique:
        return 0.0
    default = max(idf.values(), default=1.0)
    weights = {t: _weight(t, idf, default) for t in unique}
    total = sum(weights.values())
    hit = sum(w for t, w in weights.items() if t in evidence)
    return hit / total if total else 0.0


def best_evidence(
    claim_tokens: Sequence[str],
    reference: Sequence[Sentence],
    idf: Dict[str, float],
    config: Config,
) -> Tuple[float, List[int]]:
    """Best single reference sentence, then greedily add up to
    `max_evidence_sentences - 1` more if they genuinely add coverage.

    The cap matters: with no limit, a bag of words can be assembled out of the
    whole document and everything looks supported.
    """
    if not reference:
        return 0.0, []
    scored = sorted(
        ((coverage(claim_tokens, s.token_set, idf), i) for i, s in enumerate(reference)),
        key=lambda pair: (-pair[0], pair[1]),
    )
    best, chosen = scored[0][0], [scored[0][1]]
    if best < config.evidence_seed:
        return best, chosen
    union = set(reference[chosen[0]].tokens)
    while len(chosen) < config.max_evidence_sentences:
        candidates = [
            (coverage(claim_tokens, union | reference[i].token_set, idf), i)
            for i in range(len(reference))
            if i not in chosen
        ]
        if not candidates:
            break
        gain, index = max(candidates, key=lambda pair: (pair[0], -pair[1]))
        if gain <= best + 1e-9:
            break
        best, chosen = gain, chosen + [index]
        union |= reference[index].token_set
    return best, sorted(chosen)


# --------------------------------------------------------------------------
# Verdicts
# --------------------------------------------------------------------------


def _judge(
    claim: Sentence,
    evidence_text: str,
    evidence_tokens: Set[str],
    score: float,
    all_reference_tokens: Set[str],
    config: Config,
) -> Tuple[str, str]:
    """Return (verdict, one-line reason)."""
    claim_numbers = numbers_with_units(claim.tokens)
    missing_numbers = [n for n, _ in claim_numbers if n not in all_reference_tokens]

    # A number clash: the claim says "60 days", the evidence says "30 days".
    clashes = []
    evidence_numbers = numbers_with_units(tokenize(evidence_text))
    for number, unit in claim_numbers:
        if number in evidence_tokens:
            continue
        for other, other_unit in evidence_numbers:
            if unit and unit == other_unit and other != number:
                clashes.append((number, other, unit))

    polarity_flip = is_negative(claim.text) != is_negative(evidence_text)

    if not config.use_number_check:
        clashes, missing_numbers = [], []
    if not config.use_polarity_check:
        polarity_flip = False

    if score >= config.contradiction_floor:
        if clashes:
            number, other, unit = clashes[0]
            return (
                CONTRADICTED,
                f"the document says {other} {unit}, the answer says {number} {unit}",
            )
        if polarity_flip:
            direction = "affirms" if not is_negative(claim.text) else "denies"
            return (
                CONTRADICTED,
                f"strong overlap with the document but the answer {direction} what it says",
            )

    if score < config.show_evidence_at:
        return NOT_SUPPORTED, "no part of the document overlaps this claim"

    if missing_numbers:
        reason = (
            "figure(s) "
            + ", ".join(missing_numbers)
            + " appear nowhere in the document"
        )
        return (PARTIAL if score >= config.partial_at else NOT_SUPPORTED, reason)

    # The claim mentions something the document does discuss - just not in the
    # text this claim actually matched. That is the signature of a claim about
    # rule A being "supported" by stitching together rules B and C, so it can
    # never be more than partial.
    elsewhere = sorted(
        t
        for t in set(claim.tokens)
        if t not in evidence_tokens and t in all_reference_tokens
    )
    if config.use_elsewhere_check and score >= config.supported_at and elsewhere:
        return (
            PARTIAL,
            "the cited text never mentions "
            + ", ".join(elsewhere[:3])
            + "; the document covers that somewhere else, which may be a different rule",
        )

    if score >= config.supported_at:
        return SUPPORTED, "every substantive word is covered by the cited text"
    if score >= config.partial_at:
        return PARTIAL, "part of the claim is covered, the rest is not in the document"
    return NOT_SUPPORTED, "only scattered words match, nothing that states the claim"


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def check(
    reference: str,
    answer: str,
    config: Config = DEFAULT_CONFIG,
    aliases: Dict[str, str] | None = None,
    find_omissions: bool = True,
) -> dict:
    """Check `answer` against `reference`.

    Returns a plain dict so it is easy to print, diff or serialise:

        {
          "claims": [{"claim", "verdict", "score", "reason", "evidence"}, ...],
          "summary": {"SUPPORTED": 2, ...},
          "off_topic": bool,
          "omissions": [str, ...],
        }
    """
    ref_sentences = [Sentence(t, tokenize(t, aliases)) for t in split_sentences(reference)]
    ref_sentences = [s for s in ref_sentences if s.tokens]
    idf = build_idf(ref_sentences)
    all_reference_tokens = {t for s in ref_sentences for t in s.tokens}

    results = []
    for text in split_sentences(answer):
        claim = Sentence(text, tokenize(text, aliases))
        if len(claim.tokens) < config.min_claim_tokens:
            continue
        score, indices = best_evidence(claim.tokens, ref_sentences, idf, config)
        evidence = [ref_sentences[i] for i in indices]
        evidence_text = " ".join(s.text for s in evidence)
        evidence_tokens = {t for s in evidence for t in s.tokens}
        verdict, reason = _judge(
            claim, evidence_text, evidence_tokens, score, all_reference_tokens, config
        )
        results.append(
            {
                "claim": claim.text,
                "verdict": verdict,
                "score": round(score, 3),
                "reason": reason,
                "evidence": (
                    [s.text for s in evidence] if score >= config.show_evidence_at else []
                ),
            }
        )

    summary: Dict[str, int] = {}
    for item in results:
        summary[item["verdict"]] = summary.get(item["verdict"], 0) + 1

    ungrounded = bool(results) and all(r["score"] < config.ungrounded_at for r in results)

    omissions: List[str] = []
    if find_omissions:
        answer_tokens = set(tokenize(answer, aliases))
        for sentence in ref_sentences:
            if not _SALIENT_RE.search(sentence.text) and not any(
                _NUMERIC_RE.search(t) for t in sentence.tokens
            ):
                continue
            if coverage(sentence.tokens, answer_tokens, idf) < config.omission_at:
                omissions.append(sentence.text)

    return {
        "claims": results,
        "summary": summary,
        "ungrounded": ungrounded,
        "omissions": omissions,
    }


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

_MARKS = {
    SUPPORTED: "[ok]  ",
    PARTIAL: "[~]   ",
    NOT_SUPPORTED: "[x]   ",
    CONTRADICTED: "[!]   ",
}


def render(report: dict, show_evidence: bool = True) -> str:
    lines: List[str] = []
    for item in report["claims"]:
        lines.append(f"{_MARKS[item['verdict']]}{item['verdict']:<14} {item['claim']}")
        lines.append(f"        score {item['score']:.2f} - {item['reason']}")
        if show_evidence and item["evidence"]:
            for quote in item["evidence"]:
                lines.append(f"        doc: {quote}")
        lines.append("")
    order = [SUPPORTED, PARTIAL, NOT_SUPPORTED, CONTRADICTED]
    counts = ", ".join(
        f"{report['summary'][v]} {v.lower()}" for v in order if v in report["summary"]
    )
    lines.append(f"summary: {counts or 'no claims found'}")
    if report["ungrounded"]:
        lines.append(
            "warning: not one claim is grounded in the document - the answer is either "
            "off topic or invented wholesale"
        )
    if report["omissions"]:
        lines.append("possibly left out of the answer:")
        for quote in report["omissions"][:5]:
            lines.append(f"  - {quote}")
        extra = len(report["omissions"]) - 5
        if extra > 0:
            lines.append(f"  - ... and {extra} more")
    return "\n".join(lines)
