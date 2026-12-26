import asyncio
import hashlib
import ipaddress
import re
import socket
import ssl
import zlib
from dataclasses import dataclass
from email.message import Message

import certifi
import httpcore
import httpx

from .diagnostics import signal
from .schemas import EngineError

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_PDF_BYTES = 12 * 1024 * 1024
REDIRECTS = {301, 302, 303, 307, 308}
SUPPORTED_TYPES = {
    "text/html", "application/xhtml+xml", "text/plain", "application/pdf", "application/json",
}
COMPRESSED_ENCODINGS = {"gzip", "x-gzip", "deflate"}


def _decode_bounded(raw: bytes, encoding: str, limit: int) -> bytes:
    """Decompress gzip/deflate strictly within `limit` output bytes (zip-bomb safe)."""
    wbits = 16 + zlib.MAX_WBITS if encoding in {"gzip", "x-gzip"} else zlib.MAX_WBITS
    try:
        decompressor = zlib.decompressobj(wbits)
        output = decompressor.decompress(raw, limit + 1)
        if len(output) <= limit:
            output += decompressor.flush(limit + 1 - len(output))
    except zlib.error:
        # Retry raw deflate for non-zlib-wrapped deflate streams.
        if encoding != "deflate":
            raise EngineError("unsupported", "Source compression is invalid.", 415) from None
        try:
            decompressor = zlib.decompressobj(-zlib.MAX_WBITS)
            output = decompressor.decompress(raw, limit + 1)
            if len(output) <= limit:
                output += decompressor.flush(limit + 1 - len(output))
        except zlib.error:
            raise EngineError("unsupported", "Source compression is invalid.", 415) from None
    if len(output) > limit or decompressor.unconsumed_tail:
        raise EngineError("unsupported", "Decompressed source exceeds the acquisition limit.", 413)
    return output


@dataclass(frozen=True, slots=True)
class DestinationPolicy:
    public_hosts: frozenset[str] = frozenset()
    fixture_origins: frozenset[tuple[str, int]] = frozenset()
    public_web: bool = False

    def validate(self, value: str) -> httpx.URL:
        if (
            len(value.encode("utf-8", errors="surrogatepass")) > 4096
            or re.search(r'[\\<>"\x00-\x20\x7f]', value)
            or not re.match(r"https?://[^/?#]+", value, re.IGNORECASE)
            or "@" in re.split(r"[/#?]", value.split("://", 1)[1], maxsplit=1)[0]
        ):
            raise EngineError("blocked", "Destination is not allowed.", 403)
        try:
            url = httpx.URL(value).copy_with(fragment=None)
            host = url.raw_host.decode("ascii")
            port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
        except (httpx.InvalidURL, ValueError, UnicodeError):
            raise EngineError("blocked", "Destination is not allowed.", 403) from None
        fixture = (host, port) in self.fixture_origins and url.scheme == "http"
        public = (
            (host in self.public_hosts or self.public_web)
            and port == (443 if url.scheme == "https" else 80)
        )
        if not (fixture or public):
            raise EngineError("blocked", "Destination is not allowed.", 403)
        if not fixture:
            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                if "." not in host or host.rstrip(".").endswith((".localhost", ".local", ".internal")):
                    raise EngineError("blocked", "Destination is not allowed.", 403) from None
            else:
                if not self.permits_peer(host, port, str(ip)):
                    raise EngineError("blocked", "Destination is not allowed.", 403)
        return url

    def permits_peer(self, host: str, port: int, address: str) -> bool:
        ip = ipaddress.ip_address(address)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if (host, port) in self.fixture_origins:
            return ip.is_loopback
        return (host in self.public_hosts or self.public_web) and ip.is_global and not ip.is_multicast


class PinnedBackend(httpcore.AnyIOBackend):
    def __init__(self, policy: DestinationPolicy):
        self.policy = policy

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        async with asyncio.timeout(timeout):
            try:
                records = await asyncio.get_running_loop().getaddrinfo(
                    host, port, type=socket.SOCK_STREAM,
                )
            except OSError:
                raise httpcore.ConnectError("Destination could not be resolved.") from None
            addresses = list(dict.fromkeys(record[4][0] for record in records))
            if not addresses or any(not self.policy.permits_peer(host, port, ip) for ip in addresses):
                raise EngineError("blocked", "Destination resolved outside its allowed network.", 403)
            last_error = None
            for address in addresses[:8]:
                try:
                    stream = await super().connect_tcp(address, port, timeout, local_address, socket_options)
                except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                    last_error = exc
                    continue
                peer = stream.get_extra_info("server_addr")
                if not peer or not self.policy.permits_peer(host, port, peer[0]):
                    await stream.aclose()
                    raise EngineError("blocked", "Connected peer is outside its allowed network.", 403)
                return stream
            raise httpcore.ConnectError("Destination did not accept the connection.") from last_error


@dataclass(frozen=True, slots=True)
class Download:
    final_url: str
    media_type: str
    charset: str | None
    body: bytes
    etag: str | None = None
    last_modified: str | None = None
    not_modified: bool = False


def origin_of(value: str) -> tuple[str, str, int] | None:
    try:
        parsed = httpx.URL(value)
        host = parsed.raw_host.decode("ascii").lower()
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
        return (parsed.scheme.lower(), host, port) if parsed.scheme in {"http", "https"} and host else None
    except (httpx.InvalidURL, ValueError, UnicodeError):
        return None


def account_origin_matches(url: str, login_url: str) -> bool:
    target = origin_of(url)
    login = origin_of(login_url)
    return target is not None and login is not None and target == login


def account_scope_key(login_url: str, username: str, cookie: str) -> str:
    payload = f"{origin_of(login_url)}\n{username}\n{cookie}".encode("utf-8", errors="replace")
    return hashlib.sha256(payload).hexdigest()[:24]


class Fetcher:
    def __init__(
        self, policy: DestinationPolicy, *, user_agent: str = "LazerEvidenceSearch/0.3",
        host_user_agents: dict[str, str] | None = None,
    ):
        self.policy = policy
        self.user_agent = user_agent
        self.host_user_agents: dict[str, str] = {}
        if host_user_agents:
            for suffix, ua in host_user_agents.items():
                if not ua or not ua.isascii() or any(ord(ch) < 32 or ord(ch) == 127 for ch in ua):
                    raise ValueError("Host-specific User-Agent must be printable ASCII")
                self.host_user_agents[suffix.lstrip(".").casefold()] = ua
        self.pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl.create_default_context(cafile=certifi.where()),
            network_backend=PinnedBackend(policy),
            max_connections=12,
            max_keepalive_connections=8,
        )

    def user_agent_for(self, url: httpx.URL, fallback: str) -> str:
        if not self.host_user_agents:
            return fallback
        host = (url.raw_host.decode("ascii") if url.raw_host else "").rstrip(".").casefold()
        for suffix, ua in self.host_user_agents.items():
            if host == suffix or host.endswith("." + suffix):
                return ua
        return fallback

    async def close(self):
        await self.pool.aclose()

    async def fetch(
        self, value: str, *, cookie: str | None = None, allowed_origin: tuple[str, str, int] | None = None,
        etag: str | None = None, last_modified: str | None = None,
    ) -> Download:
        return await self.read(
            value, user_agent=self.user_agent, cookie=cookie, allowed_origin=allowed_origin,
            etag=etag, last_modified=last_modified,
        )

    async def fetch_json(self, value: str, user_agent: str) -> bytes:
        response = await self.read(value, json_only=True, user_agent=user_agent)
        return response.body

    async def post_json(
        self, value: str, payload: bytes, user_agent: str, extra_headers: dict[str, str] | None = None,
        *, response_headers: dict[str, str] | None = None,
    ) -> bytes:
        response = await self.read(
            value, json_only=True, user_agent=user_agent, method="POST", body=payload,
            extra_headers=extra_headers, response_headers=response_headers,
        )
        return response.body

    async def read(
        self, value: str, *, json_only: bool = False, user_agent: str = "LazerEvidenceSearch/0.3",
        method: str = "GET", body: bytes | None = None, extra_headers: dict[str, str] | None = None,
        cookie: str | None = None, allowed_origin: tuple[str, str, int] | None = None,
        etag: str | None = None, last_modified: str | None = None,
        response_headers: dict[str, str] | None = None,
    ) -> Download:
        if cookie is not None and (
            not cookie or any(ord(ch) < 32 or ord(ch) == 127 for ch in cookie) or allowed_origin is None
        ):
            raise EngineError("blocked", "Invalid session cookie scope.", 403)
        url = self.policy.validate(value)
        retried = False
        for _ in range(1 if json_only else 6):
            target = httpcore.URL(
                scheme=url.raw_scheme, host=url.raw_host, port=url.port, target=url.raw_path,
            )
            headers_out = {
                "Host": url.netloc.decode("ascii"),
                "User-Agent": user_agent if json_only else self.user_agent_for(url, user_agent),
                "Accept": "application/json" if json_only else
                          "text/html, application/xhtml+xml, application/pdf, text/plain;q=0.9, application/json;q=0.8",
                "Accept-Encoding": "identity" if json_only else "gzip, deflate",
                "Accept-Language": "en-US,en;q=0.9",
            }
            if cookie is not None and origin_of(str(url)) == allowed_origin:
                headers_out["Cookie"] = cookie
                signal("account_cookie_used")
            if method == "GET" and not json_only:
                if etag:
                    headers_out["If-None-Match"] = etag
                if last_modified:
                    headers_out["If-Modified-Since"] = last_modified
            if extra_headers:
                for name, item in extra_headers.items():
                    if name.lower() not in {"host", "accept-encoding", "content-length", "cookie"}:
                        headers_out[name] = item
            try:
                async with self.pool.stream(
                    method, target,
                    headers=headers_out,
                    content=body,
                    extensions={"timeout": {"connect": 5, "read": 12, "write": 5, "pool": 5}},
                ) as response:
                    headers = httpx.Headers(response.headers)
                    if response_headers is not None:
                        for k, v in headers.items():
                            response_headers[k.lower()] = v
                    if response.status in REDIRECTS:
                        if json_only:
                            raise EngineError("blocked", "Search provider redirected the request.", 403)
                        location = headers.get("location", "")
                        if not location or re.search(r"[\\\x00-\x20\x7f]", location):
                            raise EngineError("blocked", "Invalid redirect destination.", 403)
                        url = self.policy.validate(str(url.join(location)))
                        continue
                    if json_only and response.status == 429:
                        raise EngineError("internal", "Search provider rate limited the request.", 429)
                    if response.status in {401, 403}:
                        signal("origin_denied")
                        signal("http_403")
                        raise EngineError("blocked", "Source denied public access.", 403)
                    if response.status in {404, 410}:
                        signal("http_404")
                        raise EngineError("not_found", "Source was not found.", 404)
                    if response.status in {502, 503} and method == "GET" and not json_only and not retried:
                        retried = True
                        signal("retry_attempted")
                        await asyncio.sleep(0.25)
                        continue
                    if response.status == 304 and (etag or last_modified):
                        signal("revalidated_304")
                        return Download(
                            str(url), "text/plain", "utf-8", b"",
                            etag=headers.get("etag") or etag,
                            last_modified=headers.get("last-modified") or last_modified,
                            not_modified=True,
                        )
                    if response.status != 200:
                        signal("http_502")
                        raise EngineError("internal", "Source returned an unexpected status.", 502)
                    result = await self.read_document(url, headers, response, json_only=json_only)
                    if retried:
                        signal("retry_succeeded")
                    return result
            except (TimeoutError, httpcore.TimeoutException):
                signal("http_504")
                raise EngineError("internal", "Source acquisition timed out.", 504) from None
            except (httpcore.NetworkError, httpcore.ProtocolError, httpcore.ProxyError):
                if method == "GET" and not json_only and not retried:
                    retried = True
                    signal("retry_attempted")
                    await asyncio.sleep(0.25)
                    continue
                signal("http_502")
                raise EngineError("internal", "Source could not be acquired.", 502) from None
        raise EngineError("blocked", "Source exceeded the redirect limit.", 403)

    @staticmethod
    async def read_document(
        url: httpx.URL, headers: httpx.Headers, response: httpcore.Response, *, json_only: bool,
    ) -> Download:
        mime = Message()
        mime["Content-Type"] = headers.get("content-type", "application/octet-stream")
        media_type = mime.get_content_type()
        is_json = media_type == "application/json" or media_type.endswith("+json")
        allowed = is_json if json_only else (media_type in SUPPORTED_TYPES or is_json)
        encoding = headers.get("content-encoding", "identity").strip().lower()
        if not allowed:
            signal("http_415")
            raise EngineError("unsupported", "Source format or encoding is unsupported.", 415)
        if encoding != "identity" and (json_only or encoding not in COMPRESSED_ENCODINGS):
            signal("http_415")
            raise EngineError("unsupported", "Source format or encoding is unsupported.", 415)
        limit = 512 * 1024 if json_only else (MAX_PDF_BYTES if media_type == "application/pdf" else MAX_DOCUMENT_BYTES)
        wire_limit = limit if encoding == "identity" else min(limit, MAX_DOCUMENT_BYTES)
        length = headers.get("content-length", "")
        if length.isdecimal() and (len(length) > 10 or int(length) > wire_limit):
            signal("http_413")
            raise EngineError("unsupported", "Source exceeds the acquisition limit.", 413)
        body = bytearray()
        async for chunk in response.aiter_stream():
            if len(body) + len(chunk) > wire_limit:
                signal("http_413")
                raise EngineError("unsupported", "Source exceeds the acquisition limit.", 413)
            body.extend(chunk)
        raw = bytes(body)
        if encoding in COMPRESSED_ENCODINGS:
            raw = _decode_bounded(raw, encoding, limit)
            signal("gzip_decoded")
        return Download(
            str(url), "application/json" if is_json and not json_only else media_type,
            mime.get_content_charset(), raw,
            etag=headers.get("etag"), last_modified=headers.get("last-modified"),
        )
