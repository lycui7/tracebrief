"""Two model roles, one deterministic source of evidence and a conservative fallback."""

from typing import Literal, TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from .agents import INVESTIGATOR, REVIEWER, Draft, Ollama, Review
from .evidence import RUNBOOK, Trace, retrieve


class Brief(BaseModel):
    mode: Literal["offline", "reviewed", "fallback", "abstain"]
    finding: str
    references: dict[str, list[int]]
    evidence: list[str]
    uncertainty: str
    next_check: str
    model_note: str | None = None
    fallback_reason: str | None = None


class State(TypedDict, total=False):
    trace: Trace
    references: dict[str, list[int]]
    draft: Draft
    accepted: bool
    fallback: str
    result: Brief


def context(state: State) -> dict:
    card, witnesses = next(iter(state["references"].items()))
    return {
        "attempts": [
            {"number": i, **a.model_dump()} for i, a in enumerate(state["trace"].attempts, 1)
        ],
        "primary": {
            "card": card,
            "witnesses": witnesses,
            "finding": RUNBOOK[card].title,
            "uncertainty": RUNBOOK[card].limit,
        },
    }


def render(state: State) -> dict:
    refs = state["references"]
    evidence = [
        f"A{i} · +{a.at_ms} ms · {a.result}" for i, a in enumerate(state["trace"].attempts, 1)
    ]
    if not refs:
        return {
            "result": Brief(
                mode="abstain",
                finding="No matching runbook entry",
                references={},
                evidence=evidence,
                uncertainty="The observed status is outside the current runbook.",
                next_check="Ask the receiving team to interpret the response.",
            )
        }
    primary = RUNBOOK[next(iter(refs))]
    accepted = state.get("accepted", False)
    return {
        "result": Brief(
            mode="reviewed" if accepted else "fallback" if "fallback" in state else "offline",
            finding=primary.title,
            references=refs,
            evidence=evidence,
            uncertainty=primary.limit,
            next_check=primary.next_check,
            model_note=state["draft"].observation if accepted else None,
            fallback_reason=state.get("fallback"),
        )
    }


def build_workflow(model: Ollama | None = None):
    def lookup(state: State) -> dict:
        return {"references": retrieve(state["trace"])}

    def investigate(state: State) -> dict:
        try:
            draft = model.ask(INVESTIGATOR, context(state), Draft)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return {"fallback": "No valid investigator response"}
        card, ids = next(iter(state["references"].items()))
        if draft.card != card or draft.attempts != ids:
            return {"fallback": "Draft citations did not match the trace"}
        return {"draft": draft}

    def review(state: State) -> dict:
        evidence = {**context(state), "draft": state["draft"].model_dump()}
        try:
            verdict = model.ask(REVIEWER, evidence, Review)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return {"fallback": "No valid reviewer response"}
        return (
            {"accepted": True} if verdict.supported else {"fallback": "Reviewer rejected draft"}
        )

    graph = StateGraph(State)
    graph.add_node("retrieve", lookup)
    graph.add_node("investigate", investigate)
    graph.add_node("review", review)
    graph.add_node("render", render)
    graph.add_edge(START, "retrieve")
    graph.add_conditional_edges(
        "retrieve", lambda s: "investigate" if model and s["references"] else "render"
    )
    graph.add_conditional_edges("investigate", lambda s: "review" if "draft" in s else "render")
    graph.add_edge("review", "render")
    graph.add_edge("render", END)
    return graph.compile()


def diagnose(trace: Trace, model: Ollama | None = None) -> Brief:
    return build_workflow(model).invoke({"trace": trace})["result"]
