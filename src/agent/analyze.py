"""Two-phase agent run: gather with tools, then emit a validated verdict.

The phases are separate calls on purpose. Mixing a tool-use loop with a
constrained output format in one request is the fragile part — split, the
retrieval loop is free to iterate and the verdict is schema-validated.
"""

import anthropic

from .. import config
from ..ticker import normalize_ticker
from .prompts import SYSTEM_PROMPT
from .schema import StockVerdict
from .tools import AGENT_TOOLS

GATHER_PROMPT = (
    "Analyze {ticker}.\n\n"
    "Call list_articles for {ticker}, then read_article for every article it "
    "returns. Read all of them before forming a view. When you have read them "
    "all, summarize what each article argued and how much weight it deserves."
)

VERDICT_PROMPT = (
    "Now emit your final verdict for {ticker} as structured output.\n\n"
    "Ground every claim in the articles you just read. Set conviction using the "
    "scale in your instructions — a low score is the correct answer when the "
    "sources are thin or disagree. List the ids of the articles that drove the "
    "call, and give the publish-date span of the evidence."
)

MAX_TOOL_ITERATIONS = 12


def tool_params() -> list[dict]:
    """Serialized tool definitions for phase 2.

    ``tool_runner`` takes the decorated ``BetaFunctionTool`` objects directly,
    but ``messages.parse`` will not serialize them — it needs plain dicts. The
    definitions must still be present in phase 2, because the replayed history
    contains ``tool_use`` blocks that refer to them.
    """
    return [tool.to_dict() for tool in AGENT_TOOLS]


def build_client() -> anthropic.Anthropic:
    """Construct a client using the key from the project .env."""
    return anthropic.Anthropic(api_key=config.api_key())


def gather(client, ticker: str, emit) -> list[dict]:
    """Phase 1 — run the tool loop and return the mirrored message history.

    The runner keeps its own copy of the conversation and does not expose it,
    so the history is mirrored here as the runner iterates.
    """
    messages: list[dict] = [
        {"role": "user", "content": GATHER_PROMPT.format(ticker=ticker)}
    ]

    runner = client.beta.messages.tool_runner(
        model=config.MODEL_ID,
        max_tokens=config.MAX_TOKENS,
        system=SYSTEM_PROMPT,
        thinking={"type": "adaptive"},
        tools=AGENT_TOOLS,
        messages=messages,
        max_iterations=MAX_TOOL_ITERATIONS,
    )

    for message in runner:
        messages.append({"role": "assistant", "content": message.content})
        for block in message.content:
            if block.type == "tool_use":
                emit({"phase": "tool_call", "name": block.name, "input": block.input,
                      "message": f"  → {block.name}({block.input})"})

        tool_response = runner.generate_tool_call_response()
        if tool_response is not None:
            messages.append(tool_response)

    return messages


def decide(client, ticker: str, history: list[dict]) -> StockVerdict:
    """Phase 2 — replay the gathered history and parse a validated verdict."""
    messages = list(history) + [
        {"role": "user", "content": VERDICT_PROMPT.format(ticker=ticker)}
    ]

    response = client.beta.messages.parse(
        model=config.MODEL_ID,
        max_tokens=config.MAX_TOKENS,
        system=SYSTEM_PROMPT,
        thinking={"type": "adaptive"},
        tools=tool_params(),
        tool_choice={"type": "none"},  # phase 2 emits the verdict, it does not retrieve
        messages=messages,
        output_format=StockVerdict,
    )

    verdict = response.parsed_output
    if verdict is None:
        raise RuntimeError(
            f"The model did not return a parseable verdict "
            f"(stop_reason={response.stop_reason}). Re-run to retry."
        )
    return verdict


def analyze(ticker: str, verbose: bool = True, on_event=None) -> StockVerdict:
    """Read the scraped articles for ``ticker`` and return a validated verdict.

    ``on_event`` receives progress dicts; without one, ``verbose`` prints them.
    """
    symbol = normalize_ticker(ticker)
    client = build_client()

    def emit(event):
        if on_event:
            on_event(event)
        elif verbose:
            print(event["message"])

    emit({"phase": "analyze_start", "model": config.MODEL_ID,
          "message": f"\nAnalyzing {symbol} with {config.MODEL_ID}..."})

    history = gather(client, symbol, emit)
    verdict = decide(client, symbol, history)

    # The model is asked for the ticker it analyzed; keep it authoritative.
    if verdict.ticker.upper() != symbol:
        verdict.ticker = symbol
    return verdict
