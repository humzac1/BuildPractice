"""Data carriers passed between the scraper, storage, and the agent."""

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class ArticleRef:
    """A discovered article, before its body has been fetched."""

    article_id: str
    slug: str
    url: str
    title: str
    published_at: str | None = None


@dataclass
class Article:
    """A scraped article, as stored on disk."""

    ticker: str
    article_id: str
    slug: str
    url: str
    title: str
    author: str | None = None
    published_at: str | None = None
    scraped_at: str | None = None
    access: Literal["full", "preview"] = "full"
    summary_bullets: list[str] = field(default_factory=list)
    body: str = ""
    word_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Article":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in raw.items() if k in known})
