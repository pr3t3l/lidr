"""The hand-driven agent loop (Session 12).

An agent is not magic: it is a loop that calls an LLM which decides, executes
tools, and stops when done. We drive that loop ourselves against the OpenAI
Responses API — we do NOT delegate the tool-call chaining to any built-in agent
behaviour — because owning the loop is the only way to capture and show every
reason -> act -> observe step, which is half the exercise.

Flow per turn:
  1. client.responses.create(...) returns items in `response.output`.
  2. We scan for `function_call` items (name, arguments, call_id).
  3. If there are none, the model produced its final answer -> stop.
  4. Otherwise we run each tool, send back `function_call_output` items
     (matching call_id) chained via `previous_response_id`, and repeat.
A max-iteration guard backs up the natural stop condition.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

import openai
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.agent.tools import TOOL_SCHEMAS, dispatch

log = structlog.get_logger(__name__)

MAX_STEPS = 12

SYSTEM_PROMPT = """You are a senior software estimator working as an autonomous agent. \
You are given the transcript of a client meeting and must produce a grounded effort \
estimate (in engineering hours) for the project described.

Method:
1. Read the transcript and DECOMPOSE the project into its distinct components \
(for example: a payments backend, an ERP integration, a mobile app). Identify each one.
2. For EACH component separately, call search_budgets with a focused query to gather \
historical reference amounts. Do not bundle several components into a single search — \
one search per component gives cleaner precedents.
3. When you have references for the components, call calculate_estimate with all \
components and the reference amounts you found, to obtain the per-component breakdown \
and the total.
4. Then call validate_estimate once, as the last step, to guardrail-check the result.
5. Finally, write the structured estimate: the component breakdown with per-component \
hours, the total, and any component that has no historical precedent.

Rules:
- Only use amounts that came back from search_budgets. If a component has no precedent, \
say so explicitly instead of inventing a number.
- Think about how many components there are before you start searching."""


@dataclass
class TraceStep:
    step: int
    reasoning: str
    tool: str
    arguments: dict
    observation: str


@dataclass
class AgentResult:
    final_text: str
    estimate: dict | None
    trace: list[TraceStep] = field(default_factory=list)
    n_steps: int = 0
    stopped_reason: str = "final"

    def to_dict(self) -> dict:
        return {
            "final_text": self.final_text,
            "estimate": self.estimate,
            "n_steps": self.n_steps,
            "stopped_reason": self.stopped_reason,
            "trace": [asdict(s) for s in self.trace],
        }


_client: openai.OpenAI | None = None


def _get_client() -> openai.OpenAI:
    global _client
    if _client is None:
        _client = openai.OpenAI(api_key=settings.openai_api_key)
    return _client


def _reasoning_text(output_items) -> str:
    """Join any reasoning-summary text the model emitted this turn."""
    parts: list[str] = []
    for item in output_items:
        if getattr(item, "type", None) != "reasoning":
            continue
        for s in getattr(item, "summary", None) or []:
            text = getattr(s, "text", None) or (s.get("text") if isinstance(s, dict) else None)
            if text:
                parts.append(text)
    return " ".join(parts).strip() or "(no reasoning summary emitted)"


def _function_calls(output_items):
    return [it for it in output_items if getattr(it, "type", None) == "function_call"]


def _summarize_observation(name: str, result: dict) -> str:
    if name == "search_budgets":
        top = ", ".join(
            f"{i.get('budget_id')}:{i.get('reference_amount')}h" for i in result.get("items", [])[:5]
        )
        return f"{result.get('count', 0)} items [{top}]"
    if name == "calculate_estimate":
        return (
            f"total={result.get('total_estimated')}h over "
            f"{len(result.get('breakdown', []))} components"
        )
    if name == "validate_estimate":
        return f"ok={result.get('ok')}, {result.get('issue_count', 0)} issues"
    return json.dumps(result)[:200]


async def run_agent(
    session: AsyncSession,
    transcript: str,
    *,
    model: str | None = None,
    effort: str = "medium",
    request_id: str = "agent",
) -> AgentResult:
    model = model or settings.agent_model
    client = _get_client()

    response = await _create(
        client, model, effort, instructions=SYSTEM_PROMPT, user_input=transcript
    )

    result = AgentResult(final_text="", estimate=None)
    for step in range(1, MAX_STEPS + 1):
        reasoning = _reasoning_text(response.output)
        calls = _function_calls(response.output)

        if not calls:
            result.final_text = response.output_text
            result.n_steps = step - 1
            result.stopped_reason = "final"
            break

        outputs = []
        for call in calls:
            arguments = json.loads(call.arguments)
            observation = await dispatch(session, call.name, arguments)
            if call.name == "calculate_estimate":
                result.estimate = observation
            result.trace.append(
                TraceStep(
                    step=len(result.trace) + 1,
                    reasoning=reasoning,
                    tool=call.name,
                    arguments=arguments,
                    observation=_summarize_observation(call.name, observation),
                )
            )
            log.info(
                "agent_step",
                request_id=request_id,
                step=len(result.trace),
                tool=call.name,
                observation=result.trace[-1].observation,
            )
            outputs.append(
                {
                    "type": "function_call_output",
                    "call_id": call.call_id,
                    "output": json.dumps(observation),
                }
            )

        response = await _create(
            client, model, effort, previous_response_id=response.id, tool_outputs=outputs
        )
    else:
        # Safeguard: never loop forever.
        result.final_text = response.output_text or "(max steps reached without final answer)"
        result.n_steps = MAX_STEPS
        result.stopped_reason = "max_steps"

    log.info(
        "agent_finished",
        request_id=request_id,
        n_steps=result.n_steps,
        tool_calls=len(result.trace),
        stopped_reason=result.stopped_reason,
    )
    return result


async def _create(
    client: openai.OpenAI,
    model: str,
    effort: str,
    *,
    instructions: str | None = None,
    user_input: str | None = None,
    previous_response_id: str | None = None,
    tool_outputs: list | None = None,
):
    """One Responses API call, run off the event loop (the SDK client is sync)."""
    import asyncio

    kwargs: dict = {
        "model": model,
        "tools": TOOL_SCHEMAS,
        "reasoning": {"effort": effort, "summary": "auto"},
    }
    if instructions is not None:
        kwargs["instructions"] = instructions
    if previous_response_id is not None:
        kwargs["previous_response_id"] = previous_response_id
        kwargs["input"] = tool_outputs
    else:
        kwargs["input"] = user_input

    return await asyncio.to_thread(lambda: client.responses.create(**kwargs))
