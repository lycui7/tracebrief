# TraceBrief

**Did our webhook run twice?** The first attempt timed out. The second returned HTTP 202. The sender can prove it received an acknowledgement, but only the receiver can confirm how many times it processed the event.

TraceBrief turns a delivery trace into a short incident brief. It cites the attempts, explains what remains unknown, and suggests one check an engineer can perform. Try it offline, ask two local model roles to draft and review a summary, or connect it to an MCP client.

## Try it

With Python 3.11–3.14 and [uv](https://docs.astral.sh/uv/), run these commands from a fresh checkout.

```sh
git clone https://github.com/lycui7/tracebrief.git
cd tracebrief
uv sync --locked
uv run tracebrief --example retry
```

```text
[offline] A retry was acknowledged after a timeout
  A1 · +0 ms · timeout
  A2 · +3200 ms · 202
  RB-01 → A1, A2
  RB-05 → A1
Limit       The first attempt may also have reached the receiver. Duplicate processing is unconfirmed.
Next check  Compare the receiver's idempotency records for both attempts before any replay.
```

All examples are synthetic. The default path needs no model, network connection after installation, or API key.

| Example | Trace | What to look for |
| --- | --- | --- |
| `retry` | Timeout → 202 | Both attempts support the primary finding |
| `throttle` | 429 → 429 | The reset time remains unknown |
| `validation` | 422 | Compare validation errors with the schema |
| `mixed` | 503 → 429 | Multiple applicable runbook cards |
| `unknown` | 409 | Abstain without contacting a model |

## Inspect your own trace

Supply up to 32 attempts for **one event** in strictly increasing time order. Use elapsed milliseconds and an integer HTTP status or the string `timeout`. Omit request bodies, headers and identifiers. The input schema rejects extra fields.

```sh
echo '{"attempts":[{"at_ms":0,"result":503},{"at_ms":800,"result":429}]}' \
  | uv run tracebrief --file - --json
```

## How the agents work

```mermaid
flowchart LR
    A[Validate trace] --> B[Retrieve cards]
    B -->|No match| C[Abstain]
    B -->|Offline| D[Runbook brief]
    B -->|Local model| E[Investigator]
    E --> F{Citations valid?}
    F -->|Yes| G[Reviewer]
    F -->|No| D
    G -->|Reject or unavailable| D
    G -->|Accept| H[Brief with model note]
```

1. [Retrieval](src/tracebrief/evidence.py) matches status codes and ordered events against six runbook entries. Exact matches preserve HTTP semantics and supply the witness numbers for each citation. The first matching card in runbook order takes priority.
2. [LangGraph](src/tracebrief/workflow.py) passes the primary finding, uncertainty and trace to an investigator. A deterministic check rejects invented cards and mismatched attempt numbers.
3. A reviewer receives the evidence and draft in a separate model call. On approval, the CLI adds a labeled note. The finding and recommended check always come directly from the runbook.

For local generation, first start [Ollama](https://docs.ollama.com/) and install a model that supports [structured outputs](https://docs.ollama.com/capabilities/structured-outputs). The CLI sends requests to the local loopback address. The model is optional.

```sh
uv run tracebrief --example retry --model qwen3:8b --json
```

Both roles use the same model, so the reviewer can share the investigator's mistakes. Treat the model note as a draft. A failed check, unavailable model or invalid response returns the offline brief with a fallback reason. This tool cannot replay events or change a receiver.

## Use as an MCP server

The [stdio server](src/tracebrief/server.py) offers two read-only tools. It always uses offline mode. Configure your client with an absolute checkout path after running `uv sync --locked`.

```json
{
  "mcpServers": {
    "tracebrief": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/tracebrief", "run", "--frozen", "--offline", "tracebrief-mcp"]
    }
  }
}
```

Call `inspect_delivery` with a `trace` object as shown above, then pass a returned card ID such as `RB-01` to `read_runbook` as `card`.

## Test and package

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
uv build --wheel
uvx --from ./dist/tracebrief-0.1.0-py3-none-any.whl tracebrief --example retry
```

The [test suite](tests) checks the five examples, malformed inputs, reversed event order, fabricated references, reviewer rejection, unavailable inference, CLI errors and a real MCP client/server exchange over stdio. Tests use scripted model responses so they run without model weights.
