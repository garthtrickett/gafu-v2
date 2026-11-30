#!/usr/bin/env python3
"""List every unresolved dialogue flag, or verify a finished review before speech."""

import argparse
import hashlib
import json
import os
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from dialogue_review import (
    _flag_key,
    _known_word_matches_token,
    _span_text,
    validate_decision,
    validate_reviewed_audit,
)

VOCABULARY_GRAMMAR = {
    "の": ("の",),
    "ん": ("んじゃない", "~んです"),
    "ほう": ("〜のほうが",),
}
GRAMMAR_ALIASES = {
    "～んです": ("んじゃない", "~んです"),
    "〜ても": ("〜てもいい", "〜てあげる / 〜てくれる / 〜てもらう", "〜ても・〜でも"),
    "〜つもりだ": ("つもりだ",),
    "〜ながら": ("ながら",),
    "〜てしまう（縮約）": ("てしまう / ちゃう",),
    "〜のに": ("のに",),
    "〜かもしれない": ("かもしれない",),
}
VOICE_FLAGS = {"可能形", "受身形", "使役形", "Verb［せる・させる］"}


def load_inputs(root):
    script = (root / "scenes.json").read_bytes()
    snapshot = (root / "knowledge.json").read_bytes()
    audit = json.loads((root / "audit.json").read_bytes())
    if (
        audit.get("scriptSha256") != hashlib.sha256(script).hexdigest()
        or audit.get("knowledgeSnapshotSha256") != hashlib.sha256(snapshot).hexdigest()
    ):
        raise ValueError("The script or knowledge snapshot changed. Run audit.ts again.")
    expected = [
        (f"{scene['id']}.t{index:02}", scene["id"], turn["speaker"], turn["japanese"])
        for scene in json.loads(script)["scenes"]
        for index, turn in enumerate(scene["lines"], 1)
    ]
    audited = [
        (line["id"], line["sceneId"], line["speaker"], line["japanese"])
        for line in audit["lines"]
    ]
    knowledge = json.loads(snapshot)
    if expected != audited or audit.get("knowledgeFetchedAt") != knowledge["fetchedAt"]:
        raise ValueError("Audit line or snapshot identity mismatch. Run audit.ts again.")
    if not expected or len({line[0] for line in expected}) != len(expected):
        raise ValueError("Audit requires unique, nonempty turns.")
    return audit, knowledge["data"]


def write_json_atomic(path, value):
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def word_evidence(knowledge, lemma, part=None):
    for word in knowledge["vocabulary"]:
        if word["lemma"] == lemma and (part is None or word["partOfSpeech"] == part):
            yield {"knownVocabularyKey": word["key"]}


def token_evidence(line, span, kind):
    if kind == "knownPastVerb" and _span_text(line, span) != "んだ":
        return
    for token in line["analysis"]["tokens"]:
        token_span = token["span"]
        if token.get("status") != "known" or token.get("broadPartOfSpeech") != "verb":
            continue
        if kind == "activeKnownLexeme" and not (
            token_span["start"] <= span["start"] and span["end"] <= token_span["end"]
        ):
            continue
        for word in token.get("matches", []):
            if _known_word_matches_token(word, token):
                yield {
                    "reviewType": kind,
                    "knownVocabularyKey": word["key"],
                    "baseLemma": token["lemma"],
                    "tokenSpan": token_span,
                }


def suggestions(kind, line, flag, knowledge):
    if kind == "vocabulary":
        surface = flag["surface"]
        if surface in {"?", "？"}:
            yield "The audited span is question punctuation.", None
        words = {"好き": ("好きだ", "adjective"), "ある": ("ある", "verb")}
        if surface in words:
            for evidence in word_evidence(knowledge, *words[surface]):
                yield "The exact token matches this known vocabulary entry.", evidence
        aliases = VOCABULARY_GRAMMAR.get(surface, ())
    else:
        canonical = flag["canonicalForm"]
        spans = flag["spans"]
        if canonical in (VOICE_FLAGS | {"～んです"}) and len(spans) == 1:
            review_type = "knownPastVerb" if canonical == "～んです" else "activeKnownLexeme"
            for evidence in token_evidence(line, spans[0], review_type):
                yield "The detector span belongs to a verified known verb form.", evidence
        if canonical == "〜ても":
            for evidence in word_evidence(knowledge, "とても", "adverb"):
                yield "The detector span is inside the known adverb とても.", {
                    **evidence, "reviewType": "knownAdverb",
                }
        if canonical == "〜前に":
            for evidence in word_evidence(knowledge, "前"):
                yield "The exact temporal phrase uses the known word 前.", evidence
        aliases = GRAMMAR_ALIASES.get(canonical, ())
    for matched in aliases:
        yield f"The exact detector span uses the known grammar entry {matched}.", {
            "matchedKnownGrammar": matched,
        }


def read_decisions(path):
    if path is None:
        return []
    recorded = json.loads(path.read_bytes())
    decisions = recorded.get("reviewDecisions") if isinstance(recorded, dict) else recorded
    if not isinstance(decisions, list) or any(not isinstance(item, dict) for item in decisions):
        raise ValueError("Expected a list of review decisions.")
    return decisions


def review(audit, knowledge, previous):
    by_flag = defaultdict(list)
    discarded = []
    for decision in previous:
        try:
            key = _flag_key(decision["lineId"], decision["kind"], decision["flag"])
            by_flag[key].append(decision)
        except (KeyError, TypeError, ValueError, AttributeError):
            discarded.append({"lineId": decision.get("lineId"), "reason": "Malformed decision"})

    approved, remaining = [], []
    for line in audit["lines"]:
        for kind, field in (("vocabulary", "unresolvedVocabulary"), ("grammar", "unresolvedGrammar")):
            for flag in line[field]:
                identity = {"lineId": line["id"], "japanese": line["japanese"], "kind": kind, "flag": flag}
                key = _flag_key(line["id"], kind, flag)
                existing = by_flag.pop(key, [])
                accepted = None
                for saved in existing:
                    try:
                        validate_decision(saved, line, knowledge)
                    except ValueError as error:
                        discarded.append({"lineId": line["id"], "reason": str(error)})
                    else:
                        accepted = {**identity, "reason": saved["reason"], "evidence": saved.get("evidence")}
                        break
                if accepted is None:
                    for reason, evidence in suggestions(kind, line, flag, knowledge):
                        candidate = {**identity, "reason": reason, "evidence": evidence}
                        try:
                            validate_decision(candidate, line, knowledge)
                        except ValueError:
                            continue
                        accepted = candidate
                        break
                if accepted is None:
                    remaining.append(identity)
                else:
                    approved.append(accepted)
    for entries in by_flag.values():
        discarded.extend({"lineId": item["lineId"], "reason": "Flag no longer present"} for item in entries)
    return approved, remaining, discarded


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("--decisions", type=Path, help="Defaults to SESSION/review-decisions.json if present")
    parser.add_argument("--verify", action="store_true", help="Check the finished audit without writing files")
    args = parser.parse_args()
    root = args.session
    audit, knowledge = load_inputs(root)
    if args.verify:
        summary = validate_reviewed_audit(audit, knowledge)
        print(json.dumps({"scenes": audit["sceneCount"], "turns": audit["turnCount"], **summary}))
        return 0

    path = args.decisions or root / "review-decisions.json"
    previous = read_decisions(path if args.decisions or path.exists() else None)
    approved, remaining, discarded = review(audit, knowledge, previous)
    audit["reviewDecisions"] = approved
    audit.pop("reviewSummary", None)
    if not remaining:
        audit["reviewSummary"] = validate_reviewed_audit(audit, knowledge)
    state = {
        "scriptSha256": audit["scriptSha256"],
        "knowledgeSnapshotSha256": audit["knowledgeSnapshotSha256"],
        "unresolved": remaining,
        "discardedDecisions": discarded,
    }
    write_json_atomic(root / "review-queue.json", state)
    write_json_atomic(root / "audit.json", audit)
    print(json.dumps({
        "status": "needsRevision" if remaining else "ready",
        "scenes": audit["sceneCount"],
        "turns": audit["turnCount"],
        "reviewed": len(approved),
        "remaining": len(remaining),
        "discardedDecisions": len(discarded),
        "queue": str(root / "review-queue.json"),
    }))
    return 2 if remaining else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        sys.exit(str(error))
