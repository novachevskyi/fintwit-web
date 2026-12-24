"""Response contracts shared by the market heatmap and sector overview."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class HeatmapMetadata(BaseModel):
    source: Literal["unusual_whales", "tradingview"]
    as_of: datetime
    stale: bool = False


class SpyHeatmapItem(BaseModel):
    # Preserve additional fields returned by the original provider.
    model_config = ConfigDict(extra="allow")

    ticker: str
    sector: str | None = None
    industry: str | None = None
    close: float | None = None
    prev_close: float | None = None
    marketcap: float | None = None
    change_percent: float | None = None


class SpyHeatmapResponse(HeatmapMetadata):
    data: list[SpyHeatmapItem]


class SectorSubsectorPerformance(BaseModel):
    industry: str
    market_cap: float
    change_percent: float | None
    stock_count: int


class SectorPerformance(BaseModel):
    sector: str
    market_cap: float
    change_percent: float | None
    stock_count: int
    subsectors: list[SectorSubsectorPerformance]


class SectorOverviewResponse(HeatmapMetadata):
    sectors: list[SectorPerformance]
