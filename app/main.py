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

from .acquisition import (
    DestinationPolicy, Download, Fetcher, account_origin_matches, account_scope_key, origin_of,
)
from .diagnostics import CURRENT, Trace, measure, signal
from .discovery import (
    EXPLICIT_URL, CatalogProvider, DiscoveryProvider, RankedSource, ScopedDiscoveryProvider, Search,
    apply_source_quality, rerank_observed, select_candidates,
)
from .evidence import ExpiringStore, SliceStore, select_blocks
from .llm_selector import DEFAULT_GROQ_MODEL, GroqEvidenceSelector
from .parsing import Snapshot, parse
from .pdf import MAX_PAGES
from .pdf_index import PdfIndex, index_pdf
from .providers import AutomaticProvider, ExaContents
from .rendering import needs_rendering, render_html
from .retrieval import estimate_tokens
from .schemas import (
    EngineError, ErrorInfo, ErrorResponse, FindRequest, FindResponse, InspectRequest,
    InspectResponse, OpenRequest, SearchResult, Warning,
)
from .security import sanitize_detail
from .simple_pipeline import (
    DEFAULT_OUTLINE as SIMPLE_OUTLINE, SimpleDocument, SimpleSliceStore, parse_simple,
    select_hybrid_pool,
)
from .temporal import assess_document, extract_as_of

RESULT_LIMIT = 64 * 1024
EVIDENCE_LIMIT = 256 * 1024
REQUEST_LIMIT = 32 * 1024
REQUEST_DEADLINE = 18.0
MAX_OUTLINE = 4
DISCOVERY_SHORTLIST = 5
VERIFY_SECONDS = 4.0
Result = TypeVar("Result")
Input = TypeVar("Input", bound=BaseModel)


class SearchEngine:
    def __init__(
        self, policy: DestinationPolicy, discovery: DiscoveryProvider, scoped: ScopedDiscoveryProvider | None,
        *, verify_discovery: bool, user_agent: str = "LazerEvidenceSearch/0.3",
        host_user_agents: dict[str, str] | None = None,
        enable_render: bool = False, exa_contents: ExaContents | None = None,
        pipeline: str = "b", llm_selector: GroqEvidenceSelector | None = None,
    ):
        self.policy = policy
        self.discovery = discovery
        self.scoped = scoped
        self.verify_discovery = verify_discovery
        self.enable_render = enable_render
        self.exa_contents = exa_contents
        self.pipeline = pipeline
        self.llm_selector = llm_selector
        self.fetcher = Fetcher(policy, user_agent=user_agent, host_user_agents=host_user_agents)
        self.snapshots = ExpiringStore[Snapshot](24, 300)
        self.simple_docs = ExpiringStore[SimpleDocument](24, 300)
        self.large_pdfs = ExpiringStore[tuple[Download, PdfIndex]](6, 300)
        self.slices = SliceStore()
        self.simple_slices = SimpleSliceStore()
        self.fetch_locks = [asyncio.Lock() for _ in range(64)]
        self.workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="evidence")
        self.worker_slots = asyncio.Semaphore(4)

    async def close(self):
        await self.fetcher.close()
        if isinstance(self.discovery, AutomaticProvider):
            await self.discovery.close()
        if self.exa_contents is not None:
            await self.exa_contents.close()
        if self.llm_selector is not None:
            await self.llm_selector.close()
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
        measure(
            has_role=int(request.role is not None),
            has_freshness=int(request.freshness is not None),
            has_source=int(request.source is not None),
            has_account=int(request.account is not None),
            query_words=len(request.query.split()),
        )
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
        if request.source is None and candidates:
            candidates, normalized_urls = apply_source_quality(candidates, search.query)
            if normalized_urls:
                signal("source_url_normalized")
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
            observed, failed_urls, transient_failed = await self.verify_sources(selected[:DISCOVERY_SHORTLIST], search.query)
            choices, duplicates = await self.work(
                rerank_observed, search, selected, observed, self.policy,
                failed_urls=failed_urls, transient_failed_urls=transient_failed,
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

    async def verify_sources(self, candidates, query: str) -> tuple[dict[str, Snapshot], set[str], set[str]]:
        observed: dict[str, Snapshot] = {}
        failed: set[str] = set()
        transient: set[str] = set()

        async def verify(url: str):
            try:
                snapshot = await self.snapshot(url, query, allow_fallback=False)
            except EngineError as error:
                signal("candidate_fetch_failed")
                if error.status in {401, 403, 404, 410, 415, 502, 504}:
                    failed.add(url)
                    if error.status in {502, 504}:
                        transient.add(url)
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
        return observed, failed, transient

    async def revalidate_snapshot(
        self, url: str, existing: Snapshot, *,
        cookie: str | None = None, allowed_origin: tuple[str, str, int] | None = None,
    ) -> Snapshot:
        """Revalidate a cached snapshot via ETag / Last-Modified; reuse on HTTP 304."""
        if not (existing.etag or existing.last_modified):
            return existing
        download = await self.fetcher.fetch(
            url, cookie=cookie, allowed_origin=allowed_origin,
            etag=existing.etag, last_modified=existing.last_modified,
        )
        if download.not_modified:
            return existing
        return await self.work(parse, download, "", None)

    async def snapshot(
        self, url: str, query: str, *, allow_fallback: bool = True,
        cookie: str | None = None, allowed_origin: tuple[str, str, int] | None = None,
        scope: str = "",
    ) -> Snapshot:
        key = str(self.policy.validate(url))
        cache_key = (scope, key)
        lock = self.fetch_locks[hash(cache_key) % len(self.fetch_locks)]
        snapshot = self.snapshots.get(cache_key) or self.snapshots.get((cache_key, query))
        if snapshot is not None:
            return snapshot
        async with lock:
            snapshot = self.snapshots.get(cache_key) or self.snapshots.get((cache_key, query))
            if snapshot is not None:
                return snapshot
            download: Download | None = None
            pdf_index: PdfIndex | None = None
            indexed = None if scope else self.large_pdfs.get(key)
            if indexed is None:
                try:
                    download = await self.fetcher.fetch(url, cookie=cookie, allowed_origin=allowed_origin)
                except EngineError as fetch_error:
                    signal("source_fetch_failed")
                    # Optional public-only Exa Contents fallback when direct origin refuses or times out.
                    if (
                        allow_fallback and scope == "" and self.exa_contents is not None
                        and fetch_error.status in {401, 403, 504}
                    ):
                        extracted = await self.exa_contents.fetch_text(url)
                        if extracted is not None:
                            text, _title, _pub_date = extracted
                            download = Download(url, "text/plain", "utf-8", text.encode("utf-8"))
                            signal("exa_contents_fallback")
                            measure(fallback_used=1, exa_contents_fallback=1)
                    if download is None:
                        raise
                if download.media_type == "application/pdf":
                    pdf_index = await self.work(index_pdf, download.body, full_layout_limit=MAX_PAGES)
                    if pdf_index is not None and not scope:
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
            # Optional lazy Playwright fallback only for empty / JS-shell HTML.
            if allow_fallback and self.enable_render and needs_rendering(download, snapshot):
                try:
                    rendered = await render_html(
                        url, self.policy, cookie=cookie, allowed_origin=allowed_origin,
                    )
                    rendered_snapshot = await self.work(parse, rendered, query, None)
                    if rendered_snapshot.blocks:
                        download, snapshot = rendered, rendered_snapshot
                        measure(fallback_used=1, rendered_playwright=1)
                except EngineError:
                    pass
            if download.media_type != "application/pdf" or pdf_index is not None or not snapshot.partial:
                self.snapshots.put(cache_key if pdf_index is None else (cache_key, query), snapshot)
            return snapshot

    async def acquire_download(
        self, url: str, query: str, *, allow_fallback: bool = True,
        cookie: str | None = None, allowed_origin: tuple[str, str, int] | None = None,
        scope: str = "",
    ) -> tuple[Download, PdfIndex | None]:
        key = str(self.policy.validate(url))
        indexed = None if scope else self.large_pdfs.get(key)
        if indexed is not None:
            return indexed
        download: Download | None = None
        try:
            download = await self.fetcher.fetch(url, cookie=cookie, allowed_origin=allowed_origin)
        except EngineError as fetch_error:
            signal("source_fetch_failed")
            if (
                allow_fallback and scope == "" and self.exa_contents is not None
                and fetch_error.status in {401, 403, 504}
            ):
                extracted = await self.exa_contents.fetch_text(url)
                if extracted is not None:
                    text, _title, _pub_date = extracted
                    download = Download(url, "text/plain", "utf-8", text.encode("utf-8"))
                    signal("exa_contents_fallback")
                    measure(fallback_used=1, exa_contents_fallback=1)
            if download is None:
                raise
        pdf_index: PdfIndex | None = None
        if download.media_type == "application/pdf":
            pdf_index = await self.work(index_pdf, download.body, full_layout_limit=MAX_PAGES)
            if pdf_index is not None and not scope:
                self.large_pdfs.put(key, (download, pdf_index))
        return download, pdf_index

    async def simple_doc(
        self, url: str, query: str, *, allow_fallback: bool = True,
        cookie: str | None = None, allowed_origin: tuple[str, str, int] | None = None,
        scope: str = "",
    ) -> SimpleDocument:
        key = str(self.policy.validate(url))
        cache_key = (scope, key)
        lock = self.fetch_locks[hash(cache_key) % len(self.fetch_locks)]
        cached = self.simple_docs.get(cache_key) or self.simple_docs.get((cache_key, query))
        if cached is not None:
            return cached
        async with lock:
            cached = self.simple_docs.get(cache_key) or self.simple_docs.get((cache_key, query))
            if cached is not None:
                return cached
            download, pdf_index = await self.acquire_download(
                url, query, allow_fallback=allow_fallback,
                cookie=cookie, allowed_origin=allowed_origin, scope=scope,
            )
            try:
                doc = await self.work(parse_simple, download, query, pdf_index)
            except Exception:
                signal("parse_failed")
                raise
            if download.media_type == "application/json":
                signal("json_parsed")
            if allow_fallback and self.enable_render and (
                download.media_type in {"text/html", "application/xhtml+xml"}
                and (not doc.sections or sum(len(s.body) for s in doc.sections) < 120)
                and b"<script" in download.body.lower()
            ):
                try:
                    rendered = await render_html(
                        url, self.policy, cookie=cookie, allowed_origin=allowed_origin,
                    )
                    rendered_doc = await self.work(parse_simple, rendered, query, None)
                    if rendered_doc.sections:
                        download, doc = rendered, rendered_doc
                        measure(fallback_used=1, rendered_playwright=1)
                except EngineError:
                    pass
            if download.media_type != "application/pdf" or pdf_index is not None or not doc.partial:
                self.simple_docs.put(cache_key if pdf_index is None else (cache_key, query), doc)
            return doc

    async def inspect(self, request: InspectRequest) -> InspectResponse:
        measure(has_account=int(request.account is not None), query_words=len(request.query.split()))
        scope = ""
        cookie = None
        allowed_origin = None
        if request.account is not None:
            raw_cookie = request.account.cookie.get_secret_value().strip()
            raw_login = request.account.login_url.get_secret_value().strip()
            raw_user = request.account.username.get_secret_value()
            if not raw_cookie or not raw_login:
                signal("authorized_source_unavailable")
                return InspectResponse(outline=[], warnings=[
                    Warning(code="login_required", detail="Authorized acquisition requires a session cookie."),
                ])
            if not account_origin_matches(request.url, raw_login):
                signal("account_origin_mismatch")
                return InspectResponse(outline=[], warnings=[
                    Warning(code="login_required", detail="Session credentials do not match the requested origin."),
                ])
            cookie = raw_cookie
            allowed_origin = origin_of(raw_login)
            scope = account_scope_key(raw_login, raw_user, raw_cookie)
            measure(account_session_used=1)

        if self.pipeline == "b":
            try:
                doc = await self.simple_doc(
                    request.url, request.query, cookie=cookie, allowed_origin=allowed_origin, scope=scope,
                )
            except EngineError as error:
                if request.account is not None and error.status == 403:
                    signal("authorized_source_unavailable")
                    return InspectResponse(outline=[], warnings=[
                        Warning(code="login_required", detail="Authorized session was rejected by the source."),
                    ])
                raise
            warnings = []
            if doc.injection:
                signal("injection")
                warnings.append(Warning(code="injection", detail="A suspicious text block was omitted."))
            if doc.quoted_preserved:
                signal("security_quoted_preserved")
            if doc.partial:
                signal("parse_partial")
                detail = doc.pdf_coverage.detail() if doc.pdf_coverage else "Some source content could not be represented."
                warnings.append(Warning(code="partial", detail=sanitize_detail(detail)))
            if doc.sections:
                sample_text = "\n".join(s.body for s in doc.sections[:5])[:4000]
                assessment = assess_document(
                    sample_text, doc.doc_title,
                    published=doc.date, as_of=extract_as_of(request.query),
                )
                if assessment.warning:
                    signal("temporal_warning")
                    warnings.append(Warning(code="outdated", detail=sanitize_detail(assessment.warning)))
            if doc.pdf_coverage:
                coverage = doc.pdf_coverage
                measure(pdf_total_pages=coverage.total, pdf_screened_pages=coverage.scanned, pdf_layout_pages=coverage.laid_out)
            if not doc.sections:
                signal("parse_empty")
                warnings.append(Warning(code="not_found", detail="No readable evidence was found."))

            hybrid = await self.work(
                select_hybrid_pool, request.query, doc,
                limit=8 if self.llm_selector is not None else SIMPLE_OUTLINE,
            )
            pool = hybrid.items
            if doc.table_rows:
                signal("hybrid_pool_used")
            selected = pool[:SIMPLE_OUTLINE]
            if self.llm_selector is not None and pool:
                llm_choice = await self.llm_selector.select(
                    request.url, request.query, pool, authenticated=(scope != ""),
                    scores=hybrid.scores, top_coverage=hybrid.top_coverage,
                )
                if llm_choice is not None:
                    reordered = [pool[i] for i in llm_choice.ordered_indices[:SIMPLE_OUTLINE]]
                    if llm_choice.merged_primary is not None:
                        reordered[0] = (reordered[0][0], llm_choice.merged_primary)
                    selected = reordered
            if not selected:
                signal("missing_evidence")
            measure(parsed_blocks=len(doc.sections), outline_slices=len(selected))
            return InspectResponse(
                outline=self.simple_slices.register(request.url, doc, selected, warnings, scope=scope),
                warnings=warnings,
            )

        try:
            snapshot = await self.snapshot(
                request.url, request.query, cookie=cookie, allowed_origin=allowed_origin, scope=scope,
            )
        except EngineError as error:
            if request.account is not None and error.status == 403:
                signal("authorized_source_unavailable")
                return InspectResponse(outline=[], warnings=[
                    Warning(code="login_required", detail="Authorized session was rejected by the source."),
                ])
            raise
        warnings = []
        if snapshot.injection:
            signal("injection")
            warnings.append(Warning(code="injection", detail="A suspicious text block was omitted."))
        if snapshot.quoted_preserved:
            signal("security_quoted_preserved")
        if snapshot.partial:
            signal("parse_partial")
            detail = snapshot.pdf_coverage.detail() if snapshot.pdf_coverage else "Some source content could not be represented."
            warnings.append(Warning(code="partial", detail=sanitize_detail(detail)))
        if snapshot.blocks:
            sample_text = "\n".join(b.text for b in snapshot.blocks[:8])
            assessment = assess_document(
                sample_text, snapshot.document_title,
                published=snapshot.date, as_of=extract_as_of(request.query),
            )
            if assessment.warning:
                signal("temporal_warning")
                warnings.append(Warning(code="outdated", detail=sanitize_detail(assessment.warning)))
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
        return InspectResponse(
            outline=self.slices.register(request.url, snapshot, selected, warnings, scope=scope),
            warnings=warnings,
        )

    async def open(self, request: OpenRequest):
        measure(has_account=int(request.account is not None))
        scope = ""
        if request.account is not None:
            raw_cookie = request.account.cookie.get_secret_value().strip()
            raw_login = request.account.login_url.get_secret_value().strip()
            raw_user = request.account.username.get_secret_value()
            if not raw_cookie or not raw_login or not account_origin_matches(request.url, raw_login):
                signal("account_origin_mismatch")
                raise EngineError("blocked", "Authorized session does not match this origin.", 403)
            scope = account_scope_key(raw_login, raw_user, raw_cookie)
        self.policy.validate(request.url)
        opened = (
            self.simple_slices.open(request.url, request.slice_id, scope=scope)
            if self.pipeline == "b"
            else self.slices.open(request.url, request.slice_id, scope=scope)
        )
        if opened is None:
            signal("missing_evidence")
            raise EngineError("not_found", "No such slice for this URL.", 404)
        evidence, outline_index = opened
        measure(evidence_tokens_estimate=estimate_tokens(evidence.content), opened_outline_index=outline_index)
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
    host_user_agents: dict[str, str] | None = None,
    enable_render: bool = False,
    exa_contents: ExaContents | None = None,
    pipeline: str = "b",
    llm_selector: GroqEvidenceSelector | None = None,
) -> FastAPI:
    if scoped is not None and policy.public_web:
        raise ValueError("Use an isolated destination policy for a scoped search provider")

    @asynccontextmanager
    async def lifespan(application):
        application.state.engine = SearchEngine(
            policy, discovery, scoped, verify_discovery=verify_discovery, user_agent=user_agent,
            host_user_agents=host_user_agents, enable_render=enable_render,
            exa_contents=exa_contents, pipeline=pipeline, llm_selector=llm_selector,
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
    pipeline = os.getenv("LAZER_PIPELINE", "b").strip().lower()
    if pipeline not in {"a", "b"}:
        raise ValueError("LAZER_PIPELINE must be 'a' or 'b'")
    contact = os.getenv("LAZER_PROVIDER_CONTACT", "https://github.com/akshat-j1/lazer")
    if not contact or not contact.isascii() or any(ord(ch) < 32 or ord(ch) == 127 for ch in contact):
        raise ValueError("LAZER_PROVIDER_CONTACT must be printable ASCII")
    user_agent = f"LazerEvidenceSearch/0.3 (+{contact[:180]})"
    # Send an approved contact email ONLY to origins that explicitly require it (e.g. sec.gov).
    host_user_agents: dict[str, str] = {}
    sec_contact = "".join(
        ch for ch in os.getenv("LAZER_SEC_CONTACT", "").strip()
        if 32 < ord(ch) < 127 and ch not in "\"'`"
    )
    if sec_contact and "@" in sec_contact:
        host_user_agents["sec.gov"] = f"LazerEvidenceSearch/0.3 ({sec_contact[:180]})"
    enable_render = os.getenv("LAZER_RENDER") == "1"
    exa_key_global = os.getenv("EXA_API_KEY", "").strip()
    exa_contents = (
        ExaContents(exa_key_global, contact=contact)
        if os.getenv("LAZER_EXA_CONTENTS") == "1" and exa_key_global
        else None
    )
    llm_mode = os.getenv("LAZER_LLM_SELECTOR", "off").strip().lower()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    llm_selector = (
        GroqEvidenceSelector(
            groq_key,
            model=os.getenv("LAZER_GROQ_MODEL", DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL,
        )
        if llm_mode == "groq" and groq_key
        else None
    )
    verify_env = os.getenv("LAZER_VERIFY_DISCOVERY")
    verify_flag = (verify_env == "1") if verify_env is not None else (pipeline == "a")
    if mode in {"public", "searxng", "mwmbl", "exa"}:
        endpoint = os.getenv("LAZER_SEARXNG_URL") if mode in {"public", "searxng"} else None
        exa_key = exa_key_global if mode == "exa" else None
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
            verify_discovery=verify_flag, user_agent=user_agent,
            host_user_agents=host_user_agents, enable_render=enable_render,
            exa_contents=exa_contents, pipeline=pipeline, llm_selector=llm_selector,
        )
    discovery = CatalogProvider.load(Path(catalog)) if mode == "catalog" and catalog else CatalogProvider()
    return create_app(
        DestinationPolicy(public_hosts=hosts), discovery, user_agent=user_agent,
        host_user_agents=host_user_agents, enable_render=enable_render,
        exa_contents=exa_contents, pipeline=pipeline, llm_selector=llm_selector,
    )
