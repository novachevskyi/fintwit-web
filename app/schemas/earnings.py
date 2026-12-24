"""Provider-independent earnings calendar and reported-result contracts."""

from typing import Literal

from pydantic import BaseModel, Field


class EarningsRow(BaseModel):
    symbol: str
    name: str | None = None
    date: str
    session: Literal["pre-market", "after-hours", "unknown"] = "unknown"
    session_emoji: str | None = None
    market_cap: float | None = None
    eps_forecast: float | None = None
    eps_actual: float | None = None
    eps_currency: str | None = "USD"
    surprise_pct: float | None = None
    num_estimates: int | None = None
    fiscal_quarter_ending: str | None = None
    last_year_eps: float | None = None
    last_year_report_date: str | None = None
    website: str | None = None


class EarningsMetadata(BaseModel):
    source: str
    sources: list[str] = Field(default_factory=list)
    as_of: str | None = None
    failed_dates: list[str] = Field(default_factory=list)
    stale_dates: list[str] = Field(default_factory=list)


class EarningsCalendarDay(BaseModel):
    date: str
    count: int
    rows: list[EarningsRow]


class EarningsCalendarResponse(EarningsMetadata):
    start_date: str
    end_date: str
    days: list[EarningsCalendarDay]


class EarningsResult(EarningsRow):
    eps_actual: float
    outcome: Literal["beat", "miss", "inline"] | None


class EarningsSummary(BaseModel):
    reported: int
    beat: int
    miss: int
    inline: int


class EarningsResultsResponse(EarningsMetadata):
    start_date: str
    end_date: str
    results: list[EarningsResult]
    summary: EarningsSummary
