import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from .agents import Ollama
from .evidence import EXAMPLES, Trace, example
from .workflow import diagnose


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect attempts for one webhook event")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--example", choices=EXAMPLES, default="retry")
    inputs.add_argument("--file", type=Path, help="Trace JSON file, or - for stdin")
    parser.add_argument("--model", help="Local Ollama model, e.g. qwen3:8b")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = parser.parse_args()
    try:
        if args.file:
            raw = sys.stdin.buffer.read() if str(args.file) == "-" else args.file.read_bytes()
            trace = Trace.model_validate_json(raw)
        else:
            trace = example(args.example)
    except (OSError, ValidationError) as exc:
        msg = (
            exc.errors(include_input=False)[0]["msg"]
            if isinstance(exc, ValidationError)
            else str(exc)
        )
        parser.error(msg)

    brief = diagnose(trace, Ollama(args.model) if args.model else None)
    if args.json:
        print(brief.model_dump_json(indent=2, exclude_none=True))
        return
    print(f"[{brief.mode}] {brief.finding}")
    for line in brief.evidence:
        print(f"  {line}")
    for card, witnesses in brief.references.items():
        print(f"  {card} → " + ", ".join(f"A{i}" for i in witnesses))
    if brief.model_note:
        print("Model note  " + brief.model_note)
    if brief.fallback_reason:
        print("Fallback    " + brief.fallback_reason)
    print("Limit       " + brief.uncertainty)
    print("Next check  " + brief.next_check)


if __name__ == "__main__":
    main()
