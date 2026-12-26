import re
from dataclasses import dataclass

from .retrieval import PHRASE, STOP_WORDS, YEAR, terms

IDENTIFIER = re.compile(r"(?<!\w)(?:v?\d+(?:\.\d+){1,4}|[A-Z][A-Z0-9]{1,12}[-_]\d+[A-Za-z0-9.-]*)\b")
ENTITY = re.compile(r"(?<!\w)[A-Z][\w&'-]*(?:\s+(?:[A-Z][\w&'-]*|of|the|and)){1,7}", re.UNICODE)
TOKEN = re.compile(r"[^\W_]+(?:[-.][^\W_]+)*", re.UNICODE)
REQUEST_WORDS = frozenset(("find", "search", "retrieve", "answer", "exact", "source", "looking", "need", "me"))
ROLE_GROUPS = (
    ({"auditor", "accountant", "finance", "financial", "investor", "controller", "billing", "procurement"},
     {"audit", "audited", "ledger", "disclosure", "reconciliation", "financial", "assurance",
      "pricing", "cost", "charge", "billing", "free", "tier", "allowance", "million", "fee",
      "usd", "eur", "balance", "assets", "revenue", "income", "included", "overage"}),
    ({"engineer", "engineering", "operator", "maintainer", "technician", "developer", "architect", "sre"},
     {"installation", "maintenance", "operating", "procedure", "service", "configuration", "safety",
      "technical", "memory", "cpu", "vcpu", "gib", "mb", "limit", "latency", "throughput", "timeout",
      "runtime", "quota", "concurrency", "architecture", "limits"}),
    ({"security", "secops", "appsec", "infosec", "ciso"},
     {"security", "isolation", "isolate", "sandbox", "encryption", "encrypted", "kms", "key",
      "cve", "patch", "vulnerability", "boundary", "tenant", "iam", "tls", "auth", "access",
      "v8", "microvm", "container", "compliance", "managed"}),
    ({"legal", "counsel", "lawyer", "regulator", "compliance"},
     {"regulation", "ordinance", "exception", "applicability", "compliance", "permit", "enforcement"}),
    ({"resident", "visitor", "passenger", "public", "customer"},
     {"eligibility", "access", "schedule", "fees", "contact", "hours", "service"}),
)


def role_terms(role: str | None) -> set[str]:
    provided = set(terms(role or "")) - STOP_WORDS
    return provided.union(*(related for roles, related in ROLE_GROUPS if provided & roles))


@dataclass(frozen=True, slots=True)
class QueryPlan:
    variants: tuple[str, ...]
    phrases: tuple[str, ...]
    entities: tuple[str, ...]
    years: frozenset[str]
    identifiers: tuple[str, ...]


def analyze(query: str) -> QueryPlan:
    original = " ".join(query.split())
    phrases = tuple(dict.fromkeys(PHRASE.findall(original)))[:5]
    identifiers = tuple(dict.fromkeys(IDENTIFIER.findall(original)))[:8]
    years = frozenset(YEAR.findall(original))
    entities = []
    for match in ENTITY.findall(original):
        words = match.split()
        while words and words[0].casefold() in STOP_WORDS | REQUEST_WORDS:
            words.pop(0)
        if len(words) >= 2 and " ".join(words) not in phrases:
            entities.append(" ".join(words))
    entities = tuple(dict.fromkeys(entities))[:5]
    all_year_tokens = [match.group() for match in YEAR.finditer(original)]
    anchors = [*(f'"{phrase}"' for phrase in phrases), *entities, *identifiers, *all_year_tokens]
    protected = set(terms(" ".join(anchors)))
    intent = []
    for token in TOKEN.findall(original):
        lower = token.casefold()
        if lower not in STOP_WORDS | REQUEST_WORDS | protected and lower not in {t.casefold() for t in intent}:
            intent.append(token)
        if len(intent) == 6:
            break
    if not anchors and intent and intent[0][0].isupper() and len(intent[0]) >= 4:
        anchors = [intent.pop(0)]
    compact = " ".join(dict.fromkeys([*anchors, *(intent[:2] if anchors and (years or identifiers) else
                                                  ([] if anchors else intent))]))
    variants = tuple(dict.fromkeys(value for value in (original, compact) if value))
    return QueryPlan(variants, phrases, entities, years, identifiers)
