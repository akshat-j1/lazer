import asyncio
import json
import re
from time import monotonic
from dataclasses import dataclass, field, replace
from datetime import date
from html import unescape
from typing import Protocol
from urllib.parse import quote

import httpx

from .acquisition import DestinationPolicy, Fetcher
from .diagnostics import measure, signal
from .discovery import Candidate, Search
from .query import analyze
from .schemas import EngineError

WIKI = "https://en.wikipedia.org/w/api.php"
CROSSREF = "https://api.crossref.org/works"
MWMBL = "https://api.mwmbl.org/api/v1/search/"
EXA = "https://api.exa.ai/search"
EXA_CONTENTS = "https://api.exa.ai/contents"
EXA_TYPES = frozenset({"lite", "auto"})
PRIVATE_TEST_SUFFIX = ".sites.hack.produck.dev"
SCHOLARLY = re.compile(r"\b(?:authors?|journal|proceedings|paper|doi|peer.reviewed|study)\b", re.I)
PROVIDER_DEADLINE = 5.0
MAX_BATCH = 14


class Index(Protocol):
    endpoint: httpx.URL

    def parameters(self, query: str) -> dict[str, str | int]: ...
    def decode(self, data) -> list[Candidate]: ...


def clean(value: object, length: int) -> str:
    return unescape(re.sub(r"<[^>]*>", "", value[:length * 2]))[:length] if isinstance(value, str) else ""


def date_value(raw: object) -> date | None:
    try:
        return date.fromisoformat(raw[:10]) if isinstance(raw, str) else None
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class Wikimedia:
    endpoint: httpx.URL = httpx.URL(WIKI)

    def parameters(self, query: str) -> dict[str, str | int]:
        return {
            "action": "query", "list": "search", "srsearch": query, "srnamespace": 0,
            "srlimit": 10, "srprop": "snippet", "format": "json", "formatversion": 2, "maxlag": 3,
        }

    def decode(self, data: dict) -> list[Candidate]:
        items = data["query"]["search"]
        if not isinstance(items, list):
            raise ValueError("Invalid Wikimedia result")
        results = []
        for item in items[:10]:
            title = clean(item.get("title"), 300) if isinstance(item, dict) else ""
            if title:
                path = quote(title.replace(" ", "_"), safe="()_,")
                results.append(Candidate(f"https://en.wikipedia.org/wiki/{path}", title, clean(item.get("snippet"), 900)))
        return results


@dataclass(frozen=True, slots=True)
class Crossref:
    endpoint: httpx.URL = httpx.URL(CROSSREF)

    def parameters(self, query: str) -> dict[str, str | int]:
        return {"query.bibliographic": query, "rows": 8, "select": "URL,title,container-title,publisher,published"}

    def decode(self, data: dict) -> list[Candidate]:
        items = data["message"]["items"]
        if not isinstance(items, list):
            raise ValueError("Invalid Crossref result")
        results = []
        for item in items[:8]:
            if not isinstance(item, dict) or not isinstance(item.get("URL"), str):
                continue
            title = item.get("title")
            if not isinstance(title, list) or not title or not isinstance(title[0], str):
                continue
            published = item.get("published")
            parts = published.get("date-parts") if isinstance(published, dict) else None
            try:
                stamp = date(*parts[0]) if parts and len(parts[0]) == 3 else None
            except (TypeError, ValueError):
                stamp = None
            container = item.get("container-title")
            journal = clean(container[0], 400) if isinstance(container, list) and container else ""
            results.append(Candidate(item["URL"], clean(title[0], 300), journal or clean(item.get("publisher"), 400), stamp))
        return results


@dataclass(frozen=True, slots=True)
class SearXNG:
    endpoint: httpx.URL

    def parameters(self, query: str) -> dict[str, str | int]:
        return {"q": query, "format": "json", "categories": "general"}

    def decode(self, data: dict) -> list[Candidate]:
        items = data["results"]
        if not isinstance(items, list):
            raise ValueError("Invalid SearXNG result")
        results = []
        for item in items[:MAX_BATCH]:
            if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                continue
            results.append(Candidate(
                item["url"], clean(item.get("title"), 300), clean(item.get("content"), 900),
                date_value(item.get("publishedDate")),
            ))
        return results



@dataclass(frozen=True, slots=True)
class Mwmbl:
    endpoint: httpx.URL = httpx.URL(MWMBL)

    def parameters(self, query: str) -> dict[str, str | int]:
        return {"s": query}

    @staticmethod
    def parts(items: object, length: int) -> str:
        if not isinstance(items, list):
            return ""
        values = [
            part["value"][:length] for part in items[:32]
            if isinstance(part, dict) and isinstance(part.get("value"), str)
        ]
        return clean("".join(values), length)

    def decode(self, data: object) -> list[Candidate]:
        if not isinstance(data, list):
            raise ValueError("Invalid Mwmbl search response")
        return [
            Candidate(item["url"], self.parts(item.get("title"), 300), self.parts(item.get("extract"), 900))
            for item in data[:24]
            if isinstance(item, dict) and isinstance(item.get("url"), str)
        ]

@dataclass(frozen=True, slots=True)
class Exa:
    """Optional Exa Search API adapter (POST /search). Requires user-supplied key and event approval."""

    api_key: str = field(repr=False)
    search_type: str = "lite"
    num_results: int = 10
    endpoint: httpx.URL = httpx.URL(EXA)

    def __post_init__(self):
        if (
            not self.api_key or not self.api_key.isascii()
            or any(ord(ch) < 33 or ord(ch) == 127 for ch in self.api_key)
        ):
            raise ValueError("Exa API key must be non-empty printable ASCII without whitespace")
        if self.search_type not in EXA_TYPES:
            raise ValueError("Exa search type must be 'lite' or 'auto'")
        if not 1 <= self.num_results <= 10:
            raise ValueError("Exa num_results must be between 1 and 10")

    def parameters(self, query: str) -> dict[str, str | int]:
        return {}

    def payload(self, query: str) -> bytes:
        return json.dumps({
            "query": query,
            "type": self.search_type,
            "numResults": self.num_results,
        }).encode("utf-8")

    def headers(self) -> dict[str, str]:
        return {"x-api-key": self.api_key, "Content-Type": "application/json"}

    def decode(self, data: object) -> list[Candidate]:
        if not isinstance(data, dict):
            raise ValueError("Invalid Exa search response")
        items = data.get("results")
        if not isinstance(items, list):
            raise ValueError("Invalid Exa search results")
        results = []
        for item in items[:self.num_results]:
            if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                continue
            highlights = item.get("highlights")
            snippet = ""
            if isinstance(highlights, list):
                snippet = " ".join(part for part in highlights[:3] if isinstance(part, str))
            if not snippet and isinstance(item.get("text"), str):
                snippet = item["text"]
            title = clean(item.get("title"), 300) or "Source"
            results.append(Candidate(
                item["url"], title, clean(snippet, 900), date_value(item.get("publishedDate")),
            ))
        return results


class ExaContents:
    """Optional Exa /contents fallback strictly for public, non-authenticated URLs."""

    def __init__(self, api_key: str, *, contact: str = "https://help.openai.com/", max_chars: int = 64000):
        if (
            not api_key or not api_key.isascii()
            or any(ord(ch) < 33 or ord(ch) == 127 for ch in api_key)
        ):
            raise ValueError("Exa API key must be non-empty printable ASCII without whitespace")
        self._api_key = api_key
        self.max_chars = max_chars
        self.user_agent = f"LazerEvidenceSearch/0.3 (+{contact[:180]})"
        self.endpoint = EXA_CONTENTS
        self.public_guard = DestinationPolicy(public_web=True)
        self.caller = Fetcher(DestinationPolicy(public_hosts=frozenset({"api.exa.ai"})))

    async def close(self):
        await self.caller.close()

    def permits(self, url: str) -> bool:
        try:
            parsed = self.public_guard.validate(url)
            host = (parsed.host or "").rstrip(".").casefold()
        except EngineError:
            return False
        return not host.endswith(PRIVATE_TEST_SUFFIX) and host != "sites.hack.produck.dev"

    async def fetch_text(self, url: str) -> tuple[str, str, date | None] | None:
        if not self.permits(url):
            signal("exa_contents_blocked")
            return None
        payload = json.dumps({
            "urls": [url],
            "text": {"maxCharacters": self.max_chars},
        }).encode("utf-8")
        headers = {"x-api-key": self._api_key, "Content-Type": "application/json"}
        try:
            async with asyncio.timeout(8.0):
                raw = await self.caller.post_json(self.endpoint, payload, self.user_agent, headers)
            data = json.loads(raw)
        except (EngineError, TimeoutError, ValueError, TypeError, UnicodeError):
            return None
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list) or not results or not isinstance(results[0], dict):
            return None
        item = results[0]
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            return None
        return text, clean(item.get("title"), 300), date_value(item.get("publishedDate"))


def fuse(batches: list[list[Candidate]], *, constant: int = 20) -> list[Candidate]:
    entries: dict[str, Candidate] = {}
    scores: dict[str, float] = {}
    for results in batches:
        represented: set[str] = set()
        for position, item in enumerate(results, start=1):
            if item.url in represented:
                continue
            represented.add(item.url)
            entries.setdefault(item.url, item)
            scores[item.url] = scores.get(item.url, 0) + 1 / (constant + position)
    maximum = max(scores.values(), default=1)
    return [replace(entries[url], prior=scores[url] / maximum) for url in sorted(entries, key=scores.__getitem__, reverse=True)]


class AutomaticProvider:
    """Only operator-specified SearXNG or documented open search APIs receive queries."""

    def __init__(
        self, *, open_indexes: bool, searxng_url: str | None = None,
        contact: str = "https://help.openai.com/", fusion: bool = False, mwmbl: bool = False,
        exa_api_key: str | None = None, exa_type: str = "lite",
    ):
        self.open_indexes = open_indexes
        self.mwmbl = mwmbl
        self.mwmbl_next_call = 0.0
        self.mwmbl_cooldown = 0.0
        self.exa = Exa(exa_api_key, search_type=exa_type) if exa_api_key else None
        self.caller = Fetcher(self.provider_policy(
            searxng_url, open_indexes=open_indexes, mwmbl=mwmbl, exa=self.exa is not None,
        ))
        self.searxng = SearXNG(httpx.URL(searxng_url)) if searxng_url else None
        if not contact or not contact.isascii() or any(ord(character) < 32 or ord(character) == 127 for character in contact):
            raise ValueError("Provider user-agent contact must be printable ASCII")
        self.user_agent = f"LazerEvidenceSearch/0.3 (+{contact[:180]})"
        self.fusion = fusion
        self.locks = {endpoint: asyncio.Lock() for endpoint in (WIKI, CROSSREF, MWMBL, EXA)}

    @staticmethod
    def provider_policy(
        searxng_url: str | None, *, open_indexes: bool = True, mwmbl: bool = False, exa: bool = False,
    ) -> DestinationPolicy:
        hosts: set[str] = set()
        if open_indexes:
            hosts.update({"en.wikipedia.org", "api.crossref.org"})
        if mwmbl:
            hosts.add("api.mwmbl.org")
        if exa:
            hosts.add("api.exa.ai")
        fixtures = set()
        if searxng_url:
            url = httpx.URL(searxng_url)
            if url.params or url.fragment or url.userinfo:
                raise ValueError("SearXNG requires a fixed search endpoint without credentials or parameters")
            if url.host in {"127.0.0.1", "::1"} and url.scheme == "http":
                fixtures.add((url.host, url.port or 80))
            elif url.host and url.scheme == "https":
                hosts.add(url.raw_host.decode())
            else:
                raise ValueError("SearXNG requires HTTPS or an explicitly configured loopback endpoint")
        policy = DestinationPolicy(frozenset(hosts), frozenset(fixtures))
        if searxng_url:
            policy.validate(searxng_url)
        return policy

    async def close(self):
        await self.caller.close()

    async def request(self, index: Index, query: str) -> list[Candidate] | None:
        if not query or len(query.encode("utf-8")) > 768:
            return []
        try:
            async with asyncio.timeout(8.5 if isinstance(index, Crossref) else PROVIDER_DEADLINE):
                if isinstance(index, Exa):
                    payload = await self.caller.post_json(
                        str(index.endpoint), index.payload(query), self.user_agent, index.headers(),
                    )
                else:
                    payload = await self.caller.fetch_json(
                        str(index.endpoint.copy_merge_params(index.parameters(query))), self.user_agent,
                    )
                return index.decode(json.loads(payload))
        except EngineError as error:
            if error.status == 429:
                if isinstance(index, Mwmbl):
                    self.mwmbl_cooldown = monotonic() + 60
                signal("provider_rate_limited")
            return None
        except (TimeoutError, ValueError, TypeError, KeyError, AttributeError, UnicodeError):
            return None

    async def batch(self, index: Index, variants: tuple[str, ...]) -> list[list[Candidate] | None]:
        lock = self.locks.get(str(index.endpoint))
        if isinstance(index, (Crossref, Mwmbl, Exa)):
            variants = variants[:1]
        if lock is None:
            return [await self.request(index, query) for query in variants]
        async with lock:
            if isinstance(index, Mwmbl):
                now = monotonic()
                if now < self.mwmbl_cooldown:
                    signal("provider_rate_limited")
                    return [None]
                await asyncio.sleep(max(0.0, self.mwmbl_next_call - now))
                self.mwmbl_next_call = monotonic() + 1
            return [await self.request(index, query) for query in variants]

    async def search(self, search: Search) -> list[Candidate]:
        plan = analyze(search.query)
        indexes: list[Index] = []
        if self.exa is not None:
            indexes.append(self.exa)
        if self.searxng is not None:
            indexes.append(self.searxng)
        if self.mwmbl:
            indexes.append(Mwmbl())
        if self.open_indexes:
            indexes.append(Wikimedia())
            if SCHOLARLY.search(search.query):
                indexes.append(Crossref())
        if not indexes or not plan.variants:
            return []
        async with asyncio.timeout(11):
            grouped = await asyncio.gather(*(self.batch(index, plan.variants) for index in indexes))
        batches = [batch for group in grouped for batch in group]
        failures = sum(batch is None for batch in batches)
        measure(provider_calls=len(batches), provider_failures=failures, query_variants=len(plan.variants))
        if failures:
            signal("provider_failure")
        successful = [batch for batch in batches if batch is not None]
        if not successful:
            raise EngineError("internal", "Discovery providers could not be reached.", 502)
        if self.fusion:
            return fuse(successful)
        unique = {}
        for batch in successful:
            for index, item in enumerate(batch):
                unique.setdefault(item.url, replace(item, prior=1 / (1 + index)))
        return list(unique.values())
