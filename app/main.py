import asyncio
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from contextvars import copy_context
from pathlib import Path
from time import perf_counter
from typing import TypeVar

from fastapi import FastAPI, Request
from fastapi.responses import Response
from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect

from .acquisition import DestinationPolicy, Download, Fetcher
from .diagnostics import CURRENT, Trace, measure, signal
from .discovery import (
    EXPLICIT_URL, CatalogProvider, DiscoveryProvider, RankedSource, ScopedDiscoveryProvider, Search,
    rerank_observed, select_candidates,
)
from .evidence import ExpiringStore, SliceStore, select_blocks
from .parsing import Snapshot, parse
from .pdf import MAX_PAGES
from .pdf_index import PdfIndex, index_pdf
from .providers import AutomaticProvider
from .retrieval import estimate_tokens
from .schemas import (
    EngineError, ErrorInfo, ErrorResponse, FindRequest, FindResponse, InspectRequest,
    InspectResponse, OpenRequest, SearchResult, Warning,
)

RESULT_LIMIT = 64 * 1024
EVIDENCE_LIMIT = 256 * 1024
REQUEST_LIMIT = 32 * 1024
REQUEST_DEADLINE = 18.0
MAX_OUTLINE = 12
DISCOVERY_SHORTLIST = 5
VERIFY_SECONDS = 4.0
Result = TypeVar("Result")
Input = TypeVar("Input", bound=BaseModel)


class SearchEngine:
    def __init__(
        self, policy: DestinationPolicy, discovery: DiscoveryProvider, scoped: ScopedDiscoveryProvider | None,
        *, verify_discovery: bool, user_agent: str = "LazerEvidenceSearch/0.3",
    ):
        self.policy = policy
        self.discovery = discovery
        self.scoped = scoped
        self.verify_discovery = verify_discovery
        self.fetcher = Fetcher(policy, user_agent=user_agent)
        self.snapshots = ExpiringStore[Snapshot](24, 300)
        self.large_pdfs = ExpiringStore[tuple[Download, PdfIndex]](6, 300)
        self.slices = SliceStore()
        self.fetch_locks = [asyncio.Lock() for _ in range(64)]
        self.workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="evidence")
        self.worker_slots = asyncio.Semaphore(4)

    async def close(self):
        await self.fetcher.close()
        if isinstance(self.discovery, AutomaticProvider):
            await self.discovery.close()
        self.workers.shutdown(wait=False, cancel_futures=True)

    async def work(self, task: Callable[..., Result], *args, **kwargs) -> Result:
        await self.worker_slots.acquire()
        try:
            context = copy_context()
            future = asyncio.get_running_loop().run_in_executor(self.workers, lambda: context.run(task, *args, **kwargs))
        except BaseException:
            self.worker_slots.release()
            raise

        def finished(done):
            self.worker_slots.release()
            if not done.cancelled():
                done.exception()

        future.add_done_callback(finished)
        return await asyncio.shield(future)

    async def find(self, request: FindRequest) -> FindResponse:
        if request.account is not None:
            raise EngineError("unsupported", "Authorized discovery is unavailable.", 501)
        search = Search(
            request.query, request.role,
            request.freshness.max_age_days if request.freshness else None,
        )
        start = perf_counter()
        try:
            if request.source is not None:
                signal("scoped_discovery")
                if self.scoped is None:
                    signal("scoped_provider_unconfigured")
                    raise EngineError("unsupported", "The test-site search exchange is unconfigured.", 501)
                self.policy.validate(request.source.search_url)
                candidates = await self.scoped.search_site(request.source.search_url, search)
            elif isinstance(self.discovery, AutomaticProvider):
                signal("automatic_discovery")
                public_query = EXPLICIT_URL.sub(" ", search.query).strip()
                # A permitted explicit URL is usable even when a public index is down.
                direct = any(self.allowed(match.group()) for match in EXPLICIT_URL.finditer(search.query))
                if direct:
                    candidates = []
                else:
                    candidates = await self.discovery.search(Search(public_query, search.role, search.max_age_days))
            else:
                signal("configured_discovery")
                candidates = await self.discovery.search(search)
        except (EngineError, TimeoutError):
            signal("discovery_failure")
            raise
        finally:
            measure(discovery_ms=round((perf_counter() - start) * 1000, 2))
        verify = request.source is None and self.verify_discovery
        selected = await self.work(
            select_candidates, search, candidates, self.policy, scoped=request.source is not None,
            limit=18 if verify else 10,
        )
        measure(provider_candidates=len(candidates), admissible_candidates=len(selected))
        if not selected:
            signal("discovery_empty")
            return FindResponse(results=[])

        if verify:
            began = perf_counter()
            observed, failed_urls = await self.verify_sources(selected[:DISCOVERY_SHORTLIST], search.query)
            choices, duplicates = await self.work(
                rerank_observed, search, selected, observed, self.policy, failed_urls=failed_urls,
            )
            measure(verified_sources=len(observed), duplicate_sources=duplicates,
                    verification_ms=round((perf_counter() - began) * 1000, 2))
            if choices:
                measure(top_evidence_coverage=round(choices[0].coverage, 2))
                if choices[0].candidate.url != selected[0][0].url:
                    signal("ranking_reordered")
            if choices and choices[0].coverage < 0.35:
                signal("ranking_low_confidence")
        else:
            choices = [RankedSource(candidate, reason, 0.5) for candidate, reason in selected]
        measure(results=min(len(choices), 10))
        return FindResponse(results=[
            SearchResult(
                url=ranked.candidate.url, title=ranked.candidate.title,
                date=ranked.candidate.date, trust=ranked.trust, why=ranked.reason,
            )
            for ranked in choices[:10]
        ])

    def allowed(self, url: str) -> bool:
        try:
            self.policy.validate(url)
        except EngineError:
            return False
        return True

    async def verify_sources(self, candidates, query: str) -> tuple[dict[str, Snapshot], set[str]]:
        observed: dict[str, Snapshot] = {}
        failed: set[str] = set()

        async def verify(url: str):
            try:
                snapshot = await self.snapshot(url, query)
            except EngineError as error:
                signal("candidate_fetch_failed")
                if error.status in {401, 403, 404, 410, 415, 504}:
                    failed.add(url)
                return
            except Exception:
                signal("candidate_parse_failed")
                return
            if snapshot.blocks:
                observed[url] = snapshot
            else:
                signal("candidate_parse_empty")
                failed.add(url)

        try:
            async with asyncio.timeout(VERIFY_SECONDS):
                async with asyncio.TaskGroup() as group:
                    for entry, _ in candidates:
                        group.create_task(verify(entry.url))
        except TimeoutError:
            signal("verification_budget_exhausted")
        return observed, failed

    async def snapshot(self, url: str, query: str) -> Snapshot:
        key = str(self.policy.validate(url))
        lock = self.fetch_locks[hash(key) % len(self.fetch_locks)]
        snapshot = self.snapshots.get(key) or self.snapshots.get((key, query))
        if snapshot is not None:
            return snapshot
        async with lock:
            snapshot = self.snapshots.get(key) or self.snapshots.get((key, query))
            if snapshot is not None:
                return snapshot
            indexed = self.large_pdfs.get(key)
            if indexed is None:
                try:
                    download = await self.fetcher.fetch(url)
                except EngineError:
                    signal("source_fetch_failed")
                    raise
                pdf_index = None
                if download.media_type == "application/pdf":
                    pdf_index = await self.work(index_pdf, download.body, full_layout_limit=MAX_PAGES)
                    if pdf_index is not None:
                        self.large_pdfs.put(key, (download, pdf_index))
            else:
                download, pdf_index = indexed
            try:
                snapshot = await self.work(parse, download, query, pdf_index)
            except Exception:
                signal("parse_failed")
                raise
            if download.media_type == "application/json":
                signal("json_parsed")
            if download.media_type != "application/pdf" or pdf_index is not None or not snapshot.partial:
                self.snapshots.put(key if pdf_index is None else (key, query), snapshot)
            return snapshot

    async def inspect(self, request: InspectRequest) -> InspectResponse:
        if request.account is not None:
            signal("authorized_source_unavailable")
            return InspectResponse(outline=[], warnings=[
                Warning(code="login_required", detail="Authorized acquisition is unavailable."),
            ])
        snapshot = await self.snapshot(request.url, request.query)
        warnings = []
        if snapshot.injection:
            signal("injection")
            warnings.append(Warning(code="injection", detail="A suspicious text block was omitted."))
        if snapshot.partial:
            signal("parse_partial")
            detail = snapshot.pdf_coverage.detail() if snapshot.pdf_coverage else "Some source content could not be represented."
            warnings.append(Warning(code="partial", detail=detail))
        if snapshot.pdf_coverage:
            coverage = snapshot.pdf_coverage
            measure(pdf_total_pages=coverage.total, pdf_screened_pages=coverage.scanned, pdf_layout_pages=coverage.laid_out)
        if not snapshot.blocks:
            signal("parse_empty")
            warnings.append(Warning(code="not_found", detail="No readable evidence was found."))
        selected = await self.work(select_blocks, request.query, snapshot.blocks, MAX_OUTLINE)
        if not selected:
            signal("missing_evidence")
        measure(parsed_blocks=len(snapshot.blocks), outline_slices=len(selected))
        return InspectResponse(outline=self.slices.register(request.url, snapshot, selected, warnings), warnings=warnings)

    async def open(self, request: OpenRequest):
        if request.account is not None:
            raise EngineError("blocked", "Authorized acquisition is unavailable.", 403)
        self.policy.validate(request.url)
        evidence = self.slices.open(request.url, request.slice_id)
        if evidence is None:
            signal("missing_evidence")
            raise EngineError("not_found", "No such slice for this URL.", 404)
        measure(evidence_tokens_estimate=estimate_tokens(evidence.content))
        return evidence


def encode(message: BaseModel, limit: int, *, status=200) -> Response:
    body = message.model_dump_json().encode("utf-8")
    if len(body) > limit:
        signal("response_too_large")
        raise EngineError("internal", "The response exceeds the endpoint limit.", 500)
    return Response(body, status_code=status, media_type="application/json")


def error_response(error: EngineError) -> Response:
    return encode(
        ErrorResponse(error=ErrorInfo(code=error.code, message=str(error))),
        RESULT_LIMIT, status=error.status,
    )


async def parse_request(request: Request, schema: type[Input]) -> Input:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise EngineError("unsupported", "Expected a JSON request.", 415)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > REQUEST_LIMIT:
            raise EngineError("unsupported", "Request exceeds the input limit.", 413)
        raw.extend(chunk)
    try:
        message = schema.model_validate_json(raw)
    except ValidationError:
        raise EngineError("unsupported", "Request does not match the engine contract.", 422) from None
    for name in ("account", "source"):
        if name in message.model_fields_set and getattr(message, name) is None:
            raise EngineError("unsupported", "Optional account and source fields must be objects.", 422)
    return message


def create_app(
    policy: DestinationPolicy,
    discovery: DiscoveryProvider,
    *,
    scoped: ScopedDiscoveryProvider | None = None,
    deadline: float = REQUEST_DEADLINE,
    verify_discovery: bool = False,
    user_agent: str = "LazerEvidenceSearch/0.3",
) -> FastAPI:
    if scoped is not None and policy.public_web:
        raise ValueError("Use an isolated destination policy for a scoped search provider")

    @asynccontextmanager
    async def lifespan(application):
        application.state.engine = SearchEngine(
            policy, discovery, scoped, verify_discovery=verify_discovery, user_agent=user_agent,
        )
        try:
            yield
        finally:
            await application.state.engine.close()

    application = FastAPI(
        lifespan=lifespan, redirect_slashes=False, docs_url=None, redoc_url=None, openapi_url=None,
    )

    async def execute(request, schema, method, limit):
        trace = Trace(method)
        token = CURRENT.set(trace)
        try:
            try:
                async with asyncio.timeout(deadline):
                    try:
                        payload = await parse_request(request, schema)
                    except EngineError:
                        signal("contract_invalid")
                        raise
                    operation = getattr(request.app.state.engine, method)
                    response = encode(await operation(payload), limit)
            except EngineError as error:
                if error.code == "blocked":
                    if "origin_denied" not in trace.events:
                        signal("policy_blocked")
                    signal("destination_blocked")
                response = error_response(error)
            except TimeoutError:
                signal("request_deadline")
                response = error_response(EngineError("internal", "Engine request deadline exceeded.", 504))
            except ClientDisconnect:
                signal("client_disconnected")
                response = error_response(EngineError("unsupported", "Client disconnected.", 400))
            except Exception:
                signal("internal_error")
                response = error_response(EngineError("internal", "Engine could not process the request.", 500))
            if len(response.body) >= int(limit * 0.8):
                signal("response_budget_pressure")
            response.headers["X-Request-ID"] = trace.request_id
            trace.publish(response.status_code, len(response.body))
            return response
        finally:
            CURRENT.reset(token)

    @application.exception_handler(HTTPException)
    async def handle_http_error(_request, error):
        code = "not_found" if error.status_code == 404 else "unsupported"
        return error_response(EngineError(code, "Request route or method is unsupported.", error.status_code))

    @application.post("/find")
    async def find(request: Request):
        return await execute(request, FindRequest, "find", RESULT_LIMIT)

    @application.post("/inspect")
    async def inspect(request: Request):
        return await execute(request, InspectRequest, "inspect", RESULT_LIMIT)

    @application.post("/open")
    async def open_slice(request: Request):
        return await execute(request, OpenRequest, "open", EVIDENCE_LIMIT)

    return application


def from_environment() -> FastAPI:
    catalog = os.getenv("LAZER_CATALOG")
    hosts = frozenset(host.strip().lower() for host in os.getenv("LAZER_PUBLIC_HOSTS", "").split(",") if host.strip())
    mode = os.getenv("LAZER_DISCOVERY", "catalog" if catalog else "disabled")
    if mode not in {"public", "searxng", "mwmbl", "exa", "catalog", "disabled"}:
        raise ValueError("Unsupported LAZER_DISCOVERY mode")
    contact = os.getenv("LAZER_PROVIDER_CONTACT", "https://help.openai.com/")
    if not contact or not contact.isascii() or any(ord(ch) < 32 or ord(ch) == 127 for ch in contact):
        raise ValueError("LAZER_PROVIDER_CONTACT must be printable ASCII")
    user_agent = f"LazerEvidenceSearch/0.3 (+{contact[:180]})"
    if mode in {"public", "searxng", "mwmbl", "exa"}:
        endpoint = os.getenv("LAZER_SEARXNG_URL") if mode in {"public", "searxng"} else None
        exa_key = os.getenv("EXA_API_KEY", "").strip() if mode == "exa" else None
        if mode == "searxng" and not endpoint:
            raise ValueError("LAZER_SEARXNG_URL is required for SearXNG discovery")
        if mode == "exa" and not exa_key:
            raise ValueError("EXA_API_KEY is required for Exa discovery")
        discovery = AutomaticProvider(
            open_indexes=mode == "public", searxng_url=endpoint,
            contact=contact,
            fusion=os.getenv("LAZER_RRF") == "1", mwmbl=mode == "mwmbl",
            exa_api_key=exa_key, exa_type=os.getenv("LAZER_EXA_TYPE", "lite"),
        )
        return create_app(
            DestinationPolicy(public_hosts=hosts, public_web=True), discovery,
            verify_discovery=True, user_agent=user_agent,
        )
    discovery = CatalogProvider.load(Path(catalog)) if mode == "catalog" and catalog else CatalogProvider()
    return create_app(DestinationPolicy(public_hosts=hosts), discovery, user_agent=user_agent)
