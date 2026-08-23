"""The validated shape of a verdict."""

from typing import Literal

from pydantic import BaseModel, Field


class StockVerdict(BaseModel):
    """One directional call, grounded in the retrieved articles."""

    ticker: str = Field(description="The ticker symbol analyzed, uppercase.")
    direction: Literal["Bullish", "Bearish"] = Field(
        description="The directional call the retrieved articles support on balance."
    )
    conviction: int = Field(
        ge=1,
        le=5,
        description=(
            "How strongly the articles support the call. 1 = sources conflict or are "
            "too thin; 2 = leans one way with weak support; 3 = moderate agreement; "
            "4 = clear agreement with concrete evidence; 5 = strong consensus with "
            "specific catalysts or data."
        ),
    )
    rationale: str = Field(
        description=(
            "Two to three sentences explaining the call, referencing the article "
            "titles that drove it. No hedging boilerplate."
        )
    )
    articles_considered: list[str] = Field(
        description="The article ids that drove this call, as given by list_articles."
    )
    evidence_date_range: str = Field(
        description=(
            "The publish-date span of the articles used, formatted "
            '"YYYY-MM-DD to YYYY-MM-DD".'
        )
    )
