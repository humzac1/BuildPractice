"""The analysis agent: tool-driven retrieval, then a schema-validated verdict."""

from .analyze import analyze, decide, gather  # noqa: F401
from .schema import StockVerdict  # noqa: F401
