from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

Kind = Literal["section", "table", "chart"]
WarningCode = Literal["login_required", "not_found", "outdated", "injection", "partial", "other"]
ErrorCode = Literal["unsupported", "blocked", "not_found", "internal"]
Detail = Annotated[str, StringConstraints(max_length=300)]
SliceID = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Message(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class Account(Message):
    username: SecretStr
    password: SecretStr
    login_url: SecretStr
    cookie: SecretStr


class Request(Message):
    contract: Literal["agent-search/1"]
    account: Account | None = None


class Freshness(Message):
    max_age_days: Annotated[int, Field(gt=0)]


class Source(Message):
    search_url: str


class FindRequest(Request):
    query: str
    role: str | None
    freshness: Freshness | None
    source: Source | None = None


class InspectRequest(Request):
    url: str
    query: str


class OpenRequest(Request):
    url: str
    slice_id: SliceID


class Warning(Message):
    code: WarningCode
    detail: Detail


class SearchResult(Message):
    url: str
    title: str
    date: date | None
    trust: Annotated[float, Field(ge=0, le=1)]
    why: Detail


class FindResponse(Message):
    results: Annotated[list[SearchResult], Field(max_length=10)]


class OutlineEntry(Message):
    slice_id: SliceID
    kind: Kind
    title: str
    tokens: Annotated[int, Field(ge=0)]


class InspectResponse(Message):
    outline: Annotated[list[OutlineEntry], Field(max_length=200)]
    warnings: list[Warning]


class OpenResponse(Message):
    slice_id: SliceID
    kind: Kind
    content: str
    date: date | None
    warnings: list[Warning]


class ErrorInfo(Message):
    code: ErrorCode
    message: str


class ErrorResponse(Message):
    error: ErrorInfo


class EngineError(Exception):
    def __init__(self, code: ErrorCode, message: str, status: int):
        super().__init__(message)
        self.code = code
        self.status = status
