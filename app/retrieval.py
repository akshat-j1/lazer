import math
import re
import sqlite3
from collections import Counter
from collections.abc import Sequence

WORD = re.compile(r"[^\W_]+", re.UNICODE)
COMPOUND = re.compile(r"(?<![A-Za-z0-9])(?:--)?[A-Za-z0-9]+(?:[_.-][A-Za-z0-9]+)+(?![A-Za-z0-9])")
YEAR = re.compile(r"\b(?:FY\s*)?((?:19|20)\d{2})\b", re.I)
PHRASE = re.compile(r'["“]([^"”]{2,200})["”]')
STOP_WORDS = frozenset(
    "a an and are as at be by did do does for from give how i in is it of on or "
    "please provide quote return show that the their to was were what when where "
    "which who will with would".split()
)


def terms(text: str) -> list[str]:
    return WORD.findall(text.casefold())


def estimate_tokens(text: str) -> int:
    """Cheap outline estimate. Offline evaluation uses a named tokenizer."""
    return max(len(terms(text)), (len(text.encode("utf-8")) + 3) // 4)


def rank(
    query: str,
    records: Sequence[tuple[str, str]],
    *,
    role: str | None = None,
    strong_year: bool = False,
) -> list[int]:
    query_terms = list(dict.fromkeys(word for word in terms(query) if word not in STOP_WORDS))[:48]
    if not query_terms:
        return []
    quoted = [" ".join(terms(phrase)) for phrase in PHRASE.findall(query)]
    compounds = list(dict.fromkeys(
        token.casefold() for token in COMPOUND.findall(query) if len(token) >= 4
    ))[:8]
    wanted_years = set(YEAR.findall(query))
    role_terms = set(terms(role or "")) - STOP_WORDS
    match = " OR ".join(f'"{word}"' for word in query_terms)
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute("CREATE VIRTUAL TABLE corpus USING fts5(title, body)")
        connection.executemany("INSERT INTO corpus VALUES (?, ?)", records)
        matches = connection.execute(
            "SELECT rowid - 1, -bm25(corpus, 2.0, 1.0) FROM corpus WHERE corpus MATCH ?",
            (match,),
        ).fetchall()
    finally:
        connection.close()

    if not matches:
        return []

    total_docs = max(len(records), len(matches))
    best_bm25 = max((score for _, score in matches), default=1) or 1
    doc_freq: Counter[str] = Counter()
    prepared = []
    for index, score in matches:
        title, body = records[index]
        combined = f"{title} {body}"
        tokens = terms(combined)
        counts = Counter(tokens)
        for word in query_terms:
            if word in counts:
                doc_freq[word] += 1
        prepared.append((index, score, title, body, combined, tokens, counts))

    idfs = {word: math.log1p((total_docs + 1) / (doc_freq[word] + 1)) for word in query_terms}
    total_idf = sum(idfs.values()) or 1.0
    ordered_terms = [word for word in terms(query) if word not in STOP_WORDS][:48]
    bigrams = list(dict.fromkeys(
        (ordered_terms[i], ordered_terms[i + 1]) for i in range(len(ordered_terms) - 1)
        if ordered_terms[i] != ordered_terms[i + 1]
    ))[:24]

    scored = []
    for index, score, title, body, combined, tokens, counts in prepared:
        idf_coverage = sum(idfs[word] for word in query_terms if word in counts) / total_idf
        body_has_match = bool(set(terms(body)) & set(query_terms))
        title_years = set(YEAR.findall(title))
        observed_years = title_years or set(YEAR.findall(body))
        year_score = 0.0
        if wanted_years and observed_years:
            if wanted_years & observed_years:
                year_score = 0.65 if strong_year else 0.20
            elif strong_year:
                year_score = -0.65
        normalized = f" {' '.join(tokens)} "
        phrase_score = 0.60 if any(f" {phrase} " in normalized for phrase in quoted) else 0.0
        bigram_score = 0.0
        if bigrams:
            doc_bigrams = {(tokens[i], tokens[i + 1]) for i in range(len(tokens) - 1)}
            bigram_hits = sum(pair in doc_bigrams for pair in bigrams)
            if bigram_hits:
                bigram_score = min(0.40, 0.35 * bigram_hits / len(bigrams) + 0.08)
        compound_score = 0.0
        if compounds:
            lowered = combined.casefold()
            hits = sum(token in lowered for token in compounds)
            if hits:
                compound_score = min(0.75, 0.55 * hits / len(compounds) + 0.20 * (hits == len(compounds)))
        role_score = min(0.18, 0.06 * len(role_terms & counts.keys()))
        total = (
            0.85 * idf_coverage + 0.45 * score / best_bm25 + bigram_score
            + compound_score + year_score + phrase_score + role_score
        )
        # Demote blocks that only inherited query terms from a parent heading
        # (e.g. navigation/download buttons sitting beneath a matching section title).
        if not body_has_match and total > 0:
            total *= 0.45
        scored.append((total, index))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [index for _, index in scored]
