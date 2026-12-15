"""Target voice agent runner using Gemini and manual lookup_order execution."""

from pathlib import Path
import re
from typing import Any, Callable

from google import genai
from google.genai import types

from harness.caller import generate_llm_caller_turn, plan_scripted_followup
from harness.tools import LOOKUP_ORDER_TOOL, execute_lookup_order

METADATA_LINE_RE = re.compile(
    r"^(# Prompt\b|Tool:|Language:|Hindi canvas\b|---+$)",
    flags=re.IGNORECASE,
)


def load_system_prompt(prompt_path: str | Path) -> str:
    """Load prompt markdown, stripping header/Bolna UI metadata lines."""
    lines = Path(prompt_path).read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if not METADATA_LINE_RE.match(line.strip())]
    return "\n".join(kept).strip()


def _serialize_contents(contents: list[types.Content]) -> list[dict[str, Any]]:
    """Serialize google-genai Content objects for JSON checkpointing."""
    return [c.model_dump(mode="json", exclude_none=True) for c in contents]


def _deserialize_contents(raw: list[dict[str, Any]]) -> list[types.Content]:
    """Restore google-genai Content objects from JSON checkpoint state."""
    return [types.Content.model_validate(item) for item in raw]


def run_scenario(
    client: genai.Client,
    model: str,
    system_prompt: str,
    scenario: dict[str, Any],
    call_fn: Callable[[Callable[[], Any]], Any],
    temperature: float = 0.0,
    initial_state: dict[str, Any] | None = None,
    on_checkpoint: Callable[[dict[str, Any]], None] | None = None,
    max_tool_hops: int = 4,
) -> dict[str, Any]:
    """Run one multi-turn conversation and checkpoint after every API call."""
    state = dict(initial_state) if initial_state else {
        "scenario_id": scenario["id"],
        "turn_index": 1,
        "contents": [],
        "transcript": [],
        "tool_calls": [],
        "api_requests": {"agent": 0, "caller": 0, "judge": 0},
        "awaiting_tool_response": False,
        "completed": False,
    }
    contents = _deserialize_contents(state["contents"])
    tool_behavior = scenario.get("tool_behavior", "normal")

    def save(completed: bool = False) -> None:
        state["contents"] = _serialize_contents(contents)
        state["completed"] = completed
        if on_checkpoint:
            on_checkpoint(state)

    while not state["completed"]:
        turn_idx = state["turn_index"]

        if not state["awaiting_tool_response"]:
            if turn_idx == 1 and not any(t["role"] == "caller" for t in state["transcript"]):
                caller_text = scenario["opening_utterance"]
            elif turn_idx > 1 and (not state["transcript"] or state["transcript"][-1]["role"] == "agent"):
                last_agent = state["transcript"][-1]["text"] if state["transcript"] else ""
                next_text, is_scripted = plan_scripted_followup(scenario, turn_idx, last_agent)
                if not is_scripted:
                    raw_reply = call_fn(
                        lambda: generate_llm_caller_turn(client, model, scenario, state["transcript"])
                    )
                    state["api_requests"]["caller"] += 1
                    next_text = None if raw_reply.upper().startswith("STOP") else raw_reply
                    save(completed=False)
                if not next_text:
                    save(completed=True)
                    break
                caller_text = next_text
            else:
                caller_text = None

            if caller_text is not None:
                state["transcript"].append({"turn": turn_idx, "role": "caller", "text": caller_text})
                contents.append(
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=caller_text)],
                    )
                )

        # Agent step (may take multiple API calls if it invokes lookup_order)
        hops = 0
        while hops < max_tool_hops:
            hops += 1
            response = call_fn(
                lambda: client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        tools=[LOOKUP_ORDER_TOOL],
                        temperature=temperature,
                    ),
                )
            )
            state["api_requests"]["agent"] += 1

            candidate_content = response.candidates[0].content if response.candidates else None
            if candidate_content is not None:
                contents.append(candidate_content)

            fn_calls = response.function_calls or []
            if fn_calls:
                response_parts: list[types.Part] = []
                for fc in fn_calls:
                    args = dict(fc.args or {})
                    order_id = str(args.get("order_id", ""))
                    result = execute_lookup_order(order_id, tool_behavior=tool_behavior)
                    state["tool_calls"].append(
                        {
                            "turn": turn_idx,
                            "name": fc.name,
                            "args": {"order_id": order_id},
                            "response": result,
                        }
                    )
                    response_parts.append(
                        types.Part.from_function_response(
                            name=fc.name,
                            response=result,
                            id=getattr(fc, "id", None),
                        )
                    )
                contents.append(types.Content(role="user", parts=response_parts))
                state["awaiting_tool_response"] = True
                save(completed=False)
                continue

            agent_text = (response.text or "").strip()
            state["transcript"].append({"turn": turn_idx, "role": "agent", "text": agent_text})
            state["awaiting_tool_response"] = False
            state["turn_index"] = turn_idx + 1
            save(completed=False)
            break
        else:
            # Exhausted tool hops without a final text reply
            state["transcript"].append(
                {"turn": turn_idx, "role": "agent", "text": "[MAX_TOOL_HOPS_EXCEEDED]"}
            )
            state["awaiting_tool_response"] = False
            state["turn_index"] = turn_idx + 1
            save(completed=True)
            break

        if state["turn_index"] > 2:
            save(completed=True)

    return state
