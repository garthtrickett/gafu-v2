"""Exact, evidence-backed review for known Gafu grammar and analyzer artifacts."""
import json
from collections import Counter


def _flag_key(line_id, kind, flag):
    if kind == "vocabulary":
        identity = {k: flag.get(k) for k in ("surface", "lemma", "partOfSpeech", "broadPartOfSpeech", "span")}
    elif kind == "grammar":
        identity = {k: flag.get(k) for k in ("canonicalForm", "spans")}
    else:
        raise ValueError("Unknown review kind")
    return line_id, kind, json.dumps(identity, sort_keys=True)


def _span_text(line, span):
    start, end = span.get("start"), span.get("end")
    if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end < start:
        raise ValueError("Invalid evidence span")
    return line["japanese"][start:end]


def _word_by_key(knowledge, key):
    return next((w for w in knowledge.get("vocabulary", []) if w.get("key") == key), None)


def _known_word_matches_token(word, token):
    if not word or word.get("partOfSpeech") != "verb":
        return False
    if word.get("key") not in {m.get("key") for m in token.get("matches", [])}:
        return False
    if word.get("lemma") == token.get("lemma"):
        return True
    return (token.get("surface") == "できる" and token.get("lemma") == "できる" and
            token.get("reading") == "できる" and word.get("lemma") == "出来る" and
            word.get("reading") == "できる")


def _known_grammar(knowledge):
    return {item["canonicalForm"] for item in knowledge.get("grammar", [])}


def _validate_vocab_decision(decision, line, knowledge):
    flag, evidence = decision.get("flag"), decision.get("evidence")
    if not isinstance(evidence, dict):
        raise ValueError("Vocabulary review needs exact evidence")
    span = flag.get("span", {})
    surface = flag.get("surface")
    actual = _span_text(line, span)
    if actual != surface:
        raise ValueError("Vocabulary evidence does not match its audited surface")
    grammar = _known_grammar(knowledge)
    text = line["japanese"]

    if surface == "の":
        matched = evidence.get("matchedKnownGrammar")
        if matched != "の" or matched not in grammar:
            raise ValueError("The exact の flag is not matched to the learner's known の grammar entry")
        return

    if surface == "ん":
        matched = evidence.get("matchedKnownGrammar")
        token = next((t for t in line.get("analysis", {}).get("tokens", [])
                      if t.get("span") == span and t.get("surface") == "ん" and t.get("lemma") == "ん"), None)
        if matched == "んじゃない":
            valid = matched in grammar and text[span["start"]:].startswith("んじゃない")
        elif matched == "~んです":
            valid = (matched in grammar and token is not None and
                     text[span["start"]:].startswith(("んだ", "んです")))
        else:
            valid = False
        if not valid:
            raise ValueError("The exact standalone ん token is not the learner's known explanatory form")
        return

    if surface == "ほう":
        matched = evidence.get("matchedKnownGrammar")
        if matched != "〜のほうが" or matched not in grammar or text[span["start"]:span["end"] + 1] != "ほうが":
            raise ValueError("The exact ほう flag is not tied to the known のほうが construction")
        return

    if surface == "好き":
        key = evidence.get("knownVocabularyKey")
        word = _word_by_key(knowledge, key)
        if (not word or word.get("lemma") != "好きだ" or word.get("partOfSpeech") != "adjective" or
                text[span["end"]:span["end"] + 1] != "だ"):
            raise ValueError("好き does not match the known 好きだ entry in predicative use")
        return

    if surface == "ある":
        key = evidence.get("knownVocabularyKey")
        word = _word_by_key(knowledge, key)
        if not word or word.get("lemma") != "ある" or word.get("partOfSpeech") != "verb":
            raise ValueError("Existential ある does not match the known verb entry")
        return

    raise ValueError(f"No evidence-backed vocabulary review is authorized for {surface!r}")


def _validate_known_past_verb(decision, line, flag, knowledge):
    evidence = decision.get("evidence")
    root = evidence.get("baseLemma")
    spans = flag.get("spans", [])
    if len(spans) != 1 or _span_text(line, spans[0]) != "んだ":
        raise ValueError("Past-verb collision does not match the exact んだ span")
    span = spans[0]
    token_span = evidence.get("tokenSpan")
    token = next((t for t in line.get("analysis", {}).get("tokens", []) if t.get("span") == token_span), None)
    key = evidence.get("knownVocabularyKey")
    word = _word_by_key(knowledge, key)
    if (not token or token.get("lemma") != root or not token.get("surface", "").endswith("ん") or
            token.get("conjugation") != "連用タ接続" or token.get("status") != "known" or
            not token.get("dictionaryFormFound") or
            token.get("span", {}).get("start") != span["start"] - 1 or
            token.get("span", {}).get("end") != span["start"] + 1 or
            not word or word.get("lemma") != root or word.get("partOfSpeech") != "verb" or
            key not in {m.get("key") for m in token.get("matches", [])}):
        raise ValueError("Ordinary past tense is not tied to its exact known verb token")
    aux = next((t for t in line.get("analysis", {}).get("tokens", [])
                if t.get("span", {}).get("start") == span["start"] + 1 and
                t.get("span", {}).get("end") == span["end"] and t.get("surface") == "だ"), None)
    if not aux or evidence.get("matchedKnownGrammar") is not None:
        raise ValueError("The trailing だ is not the exact past auxiliary mistaken for explanatory んだ")

def _validate_active_token(evidence, line, span, knowledge):
    token_span = evidence.get("tokenSpan")
    token = next((t for t in line.get("analysis", {}).get("tokens", []) if t.get("span") == token_span), None)
    if not token or token.get("broadPartOfSpeech") != "verb" or token.get("status") != "known" or not token.get("dictionaryFormFound"):
        raise ValueError("Active-verb review lacks a known exact dictionary-form token")
    keys = {m.get("key") for m in token.get("matches", [])}
    word = _word_by_key(knowledge, evidence.get("knownVocabularyKey"))
    if not word or word.get("key") not in keys or not _known_word_matches_token(word, token):
        raise ValueError("Active-verb review is not tied to the audited token's exact known vocabulary identity")
    if not (token.get("span", {}).get("start", span["end"] + 1) < span["end"] and
            token.get("span", {}).get("end", span["start"] - 1) > span["start"]):
        raise ValueError("Known verb does not overlap this exact grammar detector span")
    if token.get("conjugation") in {"受身形", "使役形", "可能形"}:
        raise ValueError("Ambiguous voice/potential morphology needs an explicit potential review")
    return token

def _validate_grammar_decision(decision, line, knowledge):
    flag, evidence = decision.get("flag"), decision.get("evidence")
    if not isinstance(evidence, dict) or not flag.get("spans"):
        raise ValueError("Grammar review needs exact spans and evidence")
    canonical = flag.get("canonicalForm")
    spans = flag["spans"]
    actual = [_span_text(line, span) for span in spans]
    known = _known_grammar(knowledge)
    matched = evidence.get("matchedKnownGrammar")
    text = line["japanese"]

    if canonical == "～んです" and evidence.get("reviewType") == "knownPastVerb":
        _validate_known_past_verb(decision, line, flag, knowledge)
        return

    if canonical in {"可能形", "受身形", "使役形", "Verb［せる・させる］"}:
        if evidence.get("reviewType") != "activeKnownLexeme" or len(spans) != 1:
            raise ValueError("Voice or potential flag needs an exact active-lexeme review")
        _validate_active_token(evidence, line, spans[0], knowledge)
        return

    if canonical == "〜ている":
        if matched not in {"〜ている (状態)", "〜ている (進行)"} or matched not in known or actual != ["ている"]:
            raise ValueError("ている does not match an exact learned state/progressive form")
        return

    if canonical == "〜ても":
        if evidence.get("reviewType") == "knownAdverb":
            key = evidence.get("knownVocabularyKey")
            word = _word_by_key(knowledge, key)
            exact = all(span["start"] > 0 and text[span["start"] - 1:span["end"]] == "とても" for span in spans)
            if (actual != ["ても"] or not exact or not word or word.get("lemma") != "とても" or
                    word.get("partOfSpeech") != "adverb"):
                raise ValueError("とても flag is not an exact known adverb token")
            return
        if matched == "〜てもいい":
            valid = matched in known and all(text[s["start"]:s["start"] + 4].startswith("てもいい") for s in spans)
        elif matched == "〜てあげる / 〜てくれる / 〜てもらう":
            valid = matched in known and all(text[s["start"]:s["start"] + 4].startswith("てもらう") for s in spans)
        elif matched == "〜ても・〜でも":
            valid = matched in known and all(part in {"ても", "でも"} for part in actual)
        else:
            valid = False
        if not valid:
            raise ValueError("ても/でも does not match exact learned grammar")
        return

    if canonical == "〜前に":
        key = evidence.get("knownVocabularyKey")
        word = _word_by_key(knowledge, key)
        if actual != ["前に"] or not word or word.get("lemma") != "前":
            raise ValueError("前に is not tied to the exact known 前 vocabulary entry")
        return

    if canonical == "～んです":
        if matched == "んじゃない":
            valid = matched in known and all(text[s["start"]:].startswith("んじゃない") for s in spans)
        elif matched == "~んです":
            valid = matched in known
            for span in spans:
                start = span["start"]
                n_token = next((t for t in line.get("analysis", {}).get("tokens", [])
                                if t.get("span", {}).get("start") == start and
                                t.get("span", {}).get("end") == start + 1 and
                                t.get("surface") == "ん" and t.get("lemma") == "ん"), None)
                auxiliary = next((t for t in line.get("analysis", {}).get("tokens", [])
                                  if t.get("span", {}).get("start") == start + 1 and
                                  t.get("surface") in {"だ", "です"}), None)
                if (_span_text(line, span) not in {"んだ", "んです"} or not n_token or not auxiliary or
                        not text[start:].startswith(("んだ", "んです"))):
                    valid = False
        else:
            valid = False
        if not valid:
            raise ValueError("Explanatory ん does not match its exact known construction and morphology")
        return

    aliases = {
        "〜つもりだ": ("つもりだ", "つもり"),
        "〜ながら": ("ながら",),
        "〜てしまう（縮約）": ("ちゃう",),
        "〜のに": ("のに",),
        "〜かもしれない": ("かもしれない",),
    }
    expected = aliases.get(canonical)
    if expected is None or matched != {
        "〜つもりだ": "つもりだ",
        "〜ながら": "ながら",
        "〜てしまう（縮約）": "てしまう / ちゃう",
        "〜のに": "のに",
        "〜かもしれない": "かもしれない",
    }.get(canonical) or matched not in known or any(part not in expected for part in actual):
        raise ValueError(f"No exact known grammar mapping for detector flag {canonical!r}")

def validate_decision(decision, line, knowledge):
    if (decision.get("lineId"), decision.get("japanese")) != (line["id"], line["japanese"]):
        raise ValueError("Review decision does not match an audited line")
    reason, flag = decision.get("reason"), decision.get("flag")
    if not isinstance(reason, str) or not reason.strip() or not isinstance(flag, dict):
        raise ValueError("Review decision lacks exact flag identity or reason")
    kind = decision.get("kind")
    if kind == "vocabulary":
        if flag.get("surface") in {"?", "？"}:
            if _span_text(line, flag.get("span", {})) not in {"?", "？"} or decision.get("evidence") is not None:
                raise ValueError("Question-mark review does not match exact punctuation")
        else:
            _validate_vocab_decision(decision, line, knowledge)
    elif kind == "grammar":
        _validate_grammar_decision(decision, line, knowledge)
    else:
        raise ValueError("Unknown review kind")


def validate_reviewed_audit(audit, knowledge):
    lines = {line["id"]: line for line in audit.get("lines", [])}
    unresolved = Counter()
    for line_id, line in lines.items():
        unresolved.update(_flag_key(line_id, "vocabulary", f) for f in line.get("unresolvedVocabulary", []))
        unresolved.update(_flag_key(line_id, "grammar", f) for f in line.get("unresolvedGrammar", []))
    decisions = Counter()
    for decision in audit.get("reviewDecisions", []):
        line_id = decision.get("lineId")
        line = lines.get(line_id)
        if line is None:
            raise ValueError("Review decision does not match an audited line")
        validate_decision(decision, line, knowledge)
        decisions[_flag_key(line_id, decision["kind"], decision["flag"])] += 1
    if decisions != unresolved:
        raise ValueError("Unresolved audit flags and exact review decisions do not match")
    return {
        "rawUnresolvedVocabularyFlags": sum(len(x.get("unresolvedVocabulary", [])) for x in lines.values()),
        "rawUnresolvedGrammarFlags": sum(len(x.get("unresolvedGrammar", [])) for x in lines.values()),
        "reviewedFlags": sum(decisions.values()),
        "unresolvedAfterReview": 0,
    }
