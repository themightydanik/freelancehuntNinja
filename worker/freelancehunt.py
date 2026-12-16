"""Read-only Freelancehunt v2 adapter. No provider text reaches exceptions."""

import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

import requests
from pydantic import (
    BaseModel,
    Field,
    StrictInt,
    TypeAdapter,
    ValidationError,
    field_validator,
)

PositiveInt = Annotated[StrictInt, Field(gt=0, le=9223372036854775807)]


class InvalidResponse(Exception):
    pass


class Credentials(Exception):
    pass


class ProviderPermission(Exception):
    pass


class Missing(Exception):
    pass


class Denied(Exception):
    pass


class Transient(Exception):
    def __init__(self, delay=10):
        self.delay = delay
        super().__init__("transient")


def parse(model, data):
    try:
        return TypeAdapter(model).validate_python(data)
    except ValidationError:
        raise InvalidResponse from None


class Person(BaseModel):
    id: PositiveInt
    login: str | None = None


class Employer(Person):
    type: Literal["employer"] = "employer"


class Freelancer(Person):
    type: Literal["freelancer"] = "freelancer"


class Money(BaseModel):
    amount: int | float
    currency: Literal["UAH", "RUB"]

    @field_validator("amount", mode="before")
    @classmethod
    def numeric_amount(cls, value):
        if (
            type(value) not in (int, float)
            or not 0 <= value < 10**14
            or Decimal(str(value)).as_tuple().exponent < -2
        ):
            raise ValueError("invalid amount")
        return value


class Summary(BaseModel):
    id: PositiveInt
    name: str | None = None


class ProjectFields(BaseModel):
    name: str = Field(min_length=1)
    employer: Employer | None = None
    description: str | None = None
    published_at: datetime | None = None
    budget: Money | None = None


class Project(BaseModel):
    type: Literal["project"] = "project"
    id: PositiveInt
    attributes: ProjectFields

    def row(self):
        a = self.attributes
        if not a.name.strip():
            raise InvalidResponse
        row = {
            "project_id": self.id,
            "title": a.name.strip(),
            "description": clean(a.description),
            "published_at": a.published_at.isoformat() if a.published_at else None,
        }
        if a.budget:
            row.update(budget=a.budget.amount, currency=a.budget.currency)
        if a.employer and clean(a.employer.login):
            row.update(client_id=a.employer.id, client_name=a.employer.login)
        return row


def clean(value):
    return value.strip() or None if value else None


class BidFields(BaseModel):
    freelancer: Freelancer | None = None
    project: Summary | None = None
    budget: Money | None = None
    days: StrictInt | None = Field(default=None, ge=0, le=2147483647)
    status: str | None = None
    published_at: datetime | None = None
    comment: str | None = None
    is_winner: bool | None = None


class Bid(BaseModel):
    type: Literal["bid"] = "bid"
    id: PositiveInt
    attributes: BidFields

    def row(self, account: int, project: int | None = None):
        a = self.attributes
        if project is not None and a.project and a.project.id != project:
            raise InvalidResponse
        row = {
            "bid_id": self.id,
            "days": a.days,
            "status": clean(a.status),
            "comment": clean(a.comment),
            "is_winner": a.is_winner,
            "placed_at": a.published_at.isoformat() if a.published_at else None,
        }
        if project is None:  # /my/bids is authoritative
            if a.freelancer and a.freelancer.id != account:
                raise InvalidResponse
            if not a.project or not clean(a.project.name):
                return None
            row.update(project_id=a.project.id, title=a.project.name)
        else:
            if not a.freelancer:
                return None
            row.update(project_id=project)
            if a.freelancer.id != account:
                if not clean(a.freelancer.login):
                    return None
                row.update(
                    competitor_id=a.freelancer.id, competitor_name=a.freelancer.login
                )
        if a.budget:
            row.update(price=a.budget.amount, bid_currency=a.budget.currency)
        return row


def retry_after(value):
    try:
        if value.isdigit():
            return min(3600, int(value))
        return min(
            3600,
            max(
                0,
                int((parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
                + 1,
            ),
        )
    except (TypeError, ValueError, OverflowError):
        return 0


class Client:
    def __init__(self, base: str, token: str, wait: Callable = time.sleep):
        self.base = base.rstrip("/")
        if (
            urlsplit(base).scheme != "https"
            or not urlsplit(base).hostname
            or not token.strip()
            or not token.isascii()
            or not token.isprintable()
            or token.strip() != token
            or urlsplit(base).username
            or urlsplit(base).query
        ):
            raise ValueError("configuration")
        self.session = requests.Session()
        self.session.headers.update(
            {"Authorization": "Bearer " + token, "Accept": "application/json"}
        )
        self.wait = wait
        self.next_allowed = 0.0

    def get(self, path, params=None):
        for attempt in range(3):
            # Pace sequential page/detail reads even when the provider is fast.
            remaining = self.next_allowed - time.monotonic()
            if remaining > 0:
                self.wait(remaining)
            self.next_allowed = time.monotonic() + 0.25
            delay = 2**attempt
            try:
                res = self.session.get(
                    self.base + path,
                    params=params,
                    timeout=(5, 20),
                    allow_redirects=False,
                )
                if res.status_code == 200:
                    try:
                        doc = res.json()
                    except ValueError:
                        raise InvalidResponse from None
                    if not isinstance(doc, dict) or "data" not in doc:
                        raise InvalidResponse
                    return doc
                if res.status_code == 401:
                    raise Credentials
                if res.status_code == 404:
                    raise Missing
                if res.status_code == 403:
                    raise ProviderPermission
                if res.status_code not in (408, 429) and res.status_code < 500:
                    raise InvalidResponse
                delay = max(delay, retry_after(res.headers.get("Retry-After", "")))
            except requests.RequestException:
                pass
            if attempt == 2 or delay > 15:
                raise Transient(delay)
            self.wait(delay)
            self.next_allowed = 0.0
        raise Transient

    def profile(self):
        return parse(Freelancer, self.get("/my/profile")["data"]).id

    def detail(self, ident: int):
        project = parse(Project, self.get(f"/projects/{ident}")["data"])
        if project.id != ident:
            raise InvalidResponse
        return project.row()

    def page(
        self,
        path: str,
        number: int,
        model: type[Project] | type[Bid],
        skill: int | None = None,
    ) -> tuple[list[Project] | list[Bid], int | None]:
        params = {"page[number]": number}
        if skill:
            params["filter[skill_id]"] = skill
        doc = self.get(path, params)
        items = parse(list[model], doc["data"])
        links = doc.get("links")
        if (
            not isinstance(links, dict)
            or not isinstance(links.get("self"), str)
            or not links["self"]
            or not links["self"].isprintable()
        ):
            raise InvalidResponse

        # The provider documents links.self as required and pagination links as
        # optional. No next link is therefore the terminal-page signal.
        if "next" not in links or links["next"] is None:
            return items, None
        nxt = links["next"]
        if not items or not isinstance(nxt, str) or not nxt:
            raise InvalidResponse
        if not nxt.isprintable() or re.search(r"[\\s#\\\\]|%(?![\\da-fA-F]{2})", nxt):
            raise InvalidResponse

        # Extract only the page number. Never send credentials to a returned URL.
        try:
            link = urlsplit(nxt)
            if link.scheme:
                if (
                    link.scheme not in ("http", "https")
                    or not link.hostname
                    or link.username is not None
                ):
                    raise InvalidResponse
                # urlsplit defers port validation until access.
                _ = link.port
            elif nxt.startswith("//") or not nxt.startswith(("?", "/")):
                raise InvalidResponse
            query = parse_qs(
                link.query, keep_blank_values=True, strict_parsing=True, errors="strict"
            )
        except ValueError:
            raise InvalidResponse from None
        if query.get("page[number]") != [str(number + 1)]:
            raise InvalidResponse
        return items, number + 1
