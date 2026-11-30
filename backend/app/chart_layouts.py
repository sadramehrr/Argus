from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field, FiniteFloat, model_validator


class Point(BaseModel, extra="forbid"):
    day: date
    price: FiniteFloat


class Annotation(BaseModel, extra="forbid"):
    id: Annotated[str, Field(min_length=1, max_length=48)]
    tool: Literal["marker", "level", "trend"]
    start: Point
    end: Point | None = None

    @model_validator(mode="after")
    def check_end(self):
        if self.tool == "trend":
            if self.end is None or self.start.day >= self.end.day:
                raise ValueError("Trend line requires two different dates in order")
        elif self.end is not None:
            raise ValueError("Only trend lines have a second point")
        return self


class VisibleRange(BaseModel, extra="forbid"):
    start: date
    end: date

    @model_validator(mode="after")
    def check_dates(self):
        if self.start >= self.end:
            raise ValueError("Chart range requires two dates in order")
        return self


class SavedChartLayout(BaseModel, extra="forbid"):
    style: Literal["candles", "line"] = "candles"
    scale: Literal["linear", "log"] = "linear"
    indicators: list[Literal["sma20", "ema50"]] = Field(
        default_factory=list, max_length=2
    )
    annotations: list[Annotation] = Field(default_factory=list, max_length=100)
    visible_range: VisibleRange | None = None
