"""Larkspur disruption agent. This is the file you build.

It runs right now, and it is wrong in four places. The trace shows each one
before the code does, so read the trace first:

    python3 run.py K7PQ2M --trace

Where you edit:   grep -n '✏' agent.py   (six marks, one per place)
Steps and gates:  https://anthropicpartnerbasecamp.bts.com/
"""
from __future__ import annotations
from typing import Any, Dict, List
from support import (MODEL, SYSTEM_PROMPT, call_local, execute_tool, mcp_client,
                     new_session, next_available_day, record_tool_result,
                     runtime_preamble)
from support.mock_backend import load_flights
#-----------------
#additional tools
def seats_left(flight_no, date, pax_count=1, cabin="Y"):
    for row in load_flights():
        if row["flight_no"] == flight_no and row["date"] == date:
            return {
            "seats_left_Y": row["seats_left_Y"],
            "seats_left_J": row["seats_left_J"],
        }
    return {"error": "flight not found"}

from pathlib import Path
from functools import lru_cache
import re as _re


@lru_cache(maxsize=1)
def _handbook_sections():
    root = Path(__file__).parent
    path = next((p for p in root.rglob("fare_rules_excerpt.md") if ".venv" not in p.parts), None)
    if path is None:
        return None
    sections, title, body = [], "Handbook", []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            if "".join(body).strip():
                sections.append((title, "\n".join(body).strip()))
            title, body = line.lstrip("#").strip(), []
        else:
            body.append(line)
    if "".join(body).strip():
        sections.append((title, "\n".join(body).strip()))
    return sections


def fare_rules(topic):
    sections = _handbook_sections()
    if sections is None:
        return {"error": "fare_rules_excerpt.md not found in the repo"}
    words = [w for w in _re.findall(r"[a-z]+", str(topic).lower()) if len(w) > 3]
    scored = []
    for title, body in sections:
        text = (title + " " + body).lower()
        score = sum(text.count(w) for w in words)
        if score:
            scored.append((score, title, body))
    if not scored:
        return {"covered": False, "topic": topic,
                "note": "The handbook excerpt does not cover this. Do not guess a rule.",
                "sections_available": [t for t, _ in sections]}
    scored.sort(key=lambda s: -s[0])
    return {"covered": True, "topic": topic, "source": "fare_rules_excerpt.md",
            "quote_exactly": [{"section": t, "rule_text": b} for _, t, b in scored[:3]]}
#---------------------- End ---------------
MAX_TOOL_CALLS = 8  # Larkspur's own build capped the loop here; then a human takes over.

TONE_ADDENDUM = ""                       # ✏️ Build 4, step 4.1, intelligence goal
EXTRA_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "seats_left",
        "description": (
            "Check how many seats remain on ONE SPECIFIC Larkspur flight on a "
            "given date. Use when the customer asks whether a named flight has "
            "room for their party (e.g. 'are there 3 seats on LK204 on March 5?'). "
            "Requires flight_no and date; if you don't have the flight number, ask "
            "the customer or look it up first rather than guessing. "
            "Do NOT use to find the next day with availability on a route; use "
            "next_available_day for that. Returns a seat count for that flight only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "flight_no": {"type": "string", "description": "Flight number, e.g. LK204"},
                "date":      {"type": "string", "description": "Flight date, YYYY-MM-DD"},
                "pax_count": {"type": "integer", "description": "Number of passengers in the party"},
            },
            "required": ["flight_no", "date"],
        },
    },
]  # ✏️ Build 2, step 2.1: schemas for the tools you add
LOCAL_TOOLS: Dict[str, Any] = {"seats_left": seats_left}         # ✏️ Build 2, step 2.1: the functions behind them


def text_of(response) -> str:
    """Given. The last non-empty text block, never content[0]."""
    texts = [b.text for b in response.content if getattr(b, "type", None) == "text" and b.text]
    return texts[-1] if texts else ""


def tool_results(response) -> List[Dict[str, Any]]:
    """Given. Runs every tool_use block and packages the results the way the
    API expects them back. A tool can live in three places: the MCP server,
    LOCAL_TOOLS, or support/tools.py."""
    # three branches, no try/except in this file: mcp_client.call_remote() and
    # support.call_local() answer with an error dict instead of raising, and both
    # record what came back on the trace
    results = []
    for block in response.content:
        if getattr(block, "type", None) != "tool_use":
            continue
        if block.name in mcp_client.tool_names:
            output = mcp_client.call_remote(block.name, block.input)
        elif block.name in LOCAL_TOOLS:
            output = call_local(LOCAL_TOOLS[block.name], block.name, block.input)
        else:
            output = execute_tool(block.name, block.input)
        results.append({
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": str(output),
        })
    return results


# def run_agent(pnr: str, last_name: str, message: str) -> str:            # ✏️ Build 1, step 1.2
#     """Run the tool loop until Claude stops asking for tools. Return its final text."""
#     client, tracer = new_session()
    
#     tools = tool_list()
#     messages = [
#         {"role": "user", "content": f"PNR {pnr}, last name {last_name}. {message}"},
#     ]

#     response = client.messages.create(
#         model=MODEL, max_tokens=4096, system=runtime_preamble() + SYSTEM_PROMPT + TONE_ADDENDUM,
#         thinking={"type": "adaptive"}, tools=tools, messages=messages,
#     )

#     answer = ""
#     turns = 1
#     while response.stop_reason == "tool_use" and turns < MAX_TOOL_CALLS:
#         messages.append({"role": "assistant", "content": response.content})
#         messages.append({"role": "user", "content": tool_results(response)})
#         answer = text_of(response)
#         response = client.messages.create(
#             model=MODEL, max_tokens=4096, system=runtime_preamble() + SYSTEM_PROMPT + TONE_ADDENDUM,
#             thinking={"type": "adaptive"}, tools=tools, messages=messages,
#         )
#         turns += 1

#     return text_of(response)
import copy

def with_cache(messages):
    """Copy of messages with a cache breakpoint on the last content block."""
    msgs = copy.deepcopy(messages)
    last = msgs[-1]
    if isinstance(last["content"], str):
        last["content"] = [{"type": "text", "text": last["content"]}]
    last["content"][-1]["cache_control"] = {"type": "ephemeral"}
    return msgs


def run_agent(pnr: str, last_name: str, message: str) -> str:
    """Run the tool loop until Claude stops asking for tools. Return its final text."""
    client, tracer = new_session()

    tools = tool_list()
    messages = [
        {"role": "user", "content": f"PNR {pnr}, last name {last_name}. {message}"},
    ]

    # Stable text first (cached), dynamic preamble last (not cached)
    system = [
        {"type": "text", "text": SYSTEM_PROMPT + TONE_ADDENDUM,
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": runtime_preamble()},
    ]

    response = client.messages.create(
        model=MODEL, max_tokens=4096, system=system,
        thinking={"type": "adaptive"}, tools=tools,
        messages=with_cache(messages),
    )
    log_cache(response)

    answer = ""
    turns = 1
    while response.stop_reason == "tool_use" and turns < MAX_TOOL_CALLS:
        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": tool_results(response)})
        answer = text_of(response)
        response = client.messages.create(
            model=MODEL, max_tokens=4096, system=system,
            thinking={"type": "adaptive"}, tools=tools,
            messages=with_cache(messages),
        )
        log_cache(response)
        turns += 1

    return text_of(response)


def log_cache(response):
    u = response.usage
    print(f"cache write: {u.cache_creation_input_tokens}, "
          f"cache read: {u.cache_read_input_tokens}, "
          f"uncached input: {u.input_tokens}")


# When to reach for each MCP tool. Added in front of the server's own description.
MCP_HINTS: Dict[str, str] = {
    "next_available_day": (
        "Use this for ANY question about WHEN the customer can fly again (first, earliest "
        "or soonest day with a seat), including right after a cancellation. "
        "search_alternatives only looks at the original date; this searches forward day by day. "
    ),
    "fare_rules": (
        "Use this whenever the customer asks WHY they do or do not get something "
        "(hotel, meal, refund): call it after check_policy so the reply quotes the Handbook rule. "
    ),
}


def tool_list() -> List[Dict[str, Any]]:                   # ✏️ Build 2, step 2.2
    """Given. Exactly what Claude is offered on every turn; run.py --show-tools
    prints this list."""
    mcp_tools = [dict(t, description=MCP_HINTS.get(t["name"], "") + t["description"])
                 for t in mcp_client.tools()]
    return build_tools() + EXTRA_TOOLS + mcp_tools


# ──────────────────────────────────────────────────────────────────────────────
# Below this line: what Claude is told about each tool. Step 1.3.
# The functions these describe are written and correct, in support/tools.py.
# ──────────────────────────────────────────────────────────────────────────────
def build_tools() -> List[Dict[str, Any]]:                 # ✏️ Build 1, step 1.3
    """Anthropic-shaped schemas: name, description, input_schema. What Claude is
    told about each of the nine tools, and all it is ever told."""
    return [
        {
            "name": "lookup_booking",
            "description": (
                "Retrieve a Larkspur reservation from Altura by confirmation code (PNR) "
                "and the passenger's last name. Both are required to prevent a lookup on "
                "a guessed PNR. Returns fare family, loyalty tier, the segment that needs "
                "attention, and any group/partner/minor/SSR flags relevant to scope."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}, "last_name": {"type": "string"}},
                "required": ["pnr", "last_name"],
            },
        },
        {
            "name": "get_flight_status",
            "description": (
                "Look up a Larkspur or Larkspur Link flight's current OpsFeed status for "
                "one local date: status, delay minutes, and cause. Use this before telling "
                "a customer anything about a flight's timing; never state it from memory."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "flight_no": {"type": "string"},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                },
                "required": ["flight_no", "date"],
            },
        },
        {
            "name": "search_alternatives",
            "description": "when the passenger's flight is disrupted, call this tool with the PNR to find available alternatives on the same route and date.",
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}},
                "required": ["pnr"],
            },
        },
        {
            "name": "check_policy",
            "description": (
                "Resolve what Larkspur owes this customer for the disruption: rebooking "
                "waiver, refund path, meal/hotel/ground care, goodwill eligibility and cap, "
                "and any escalation triggers. cause_code, delay_minutes and status describe "
                "what get_flight_status told you; fare_family, loyalty_tier and whether this "
                "is overnight are looked up from the booking, not asked of you. Every "
                "response carries a policy_row_id. Cite it if you reference this decision "
                "again."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "pnr": {"type": "string"},
                    "cause_code": {"type": "string", "enum": ["WX", "ATC", "MX", "CREW", "SEC"]},
                    "delay_minutes": {"type": "integer"},
                    "status": {"type": "string", "enum": ["ON_TIME", "DELAYED", "CANCELLED", "DIVERTED"]},
                    "wait_minutes_for_alternative": {"type": "integer"},
                    "chosen_option_id": {"type": "string"},
                },
                "required": ["pnr", "cause_code", "delay_minutes", "status"],
            },
        },
        {
            "name": "hold_seat",
            "description": "Place a 15-minute hold on one alternative. Reversible. It simply expires.",
            "input_schema": {
                "type": "object",
                "properties": {"option_id": {"type": "string"}, "pnr": {"type": "string"}},
                "required": ["option_id", "pnr"],
            },
        },
        {
            "name": "confirm_rebooking",
            "description": (
                "Finalize a held seat. Irreversible. Requires a confirmation_token that "
                "only the customer's own Confirm-click can produce. You cannot supply it "
                "yourself, and 'the customer said yes' in chat does not substitute for it."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"hold_id": {"type": "string"}, "confirmation_token": {"type": "string"}},
                "required": ["hold_id", "confirmation_token"],
            },
        },
        {
            "name": "issue_voucher",
            "description": (
                "Issue a meal, ground, hotel, or goodwill voucher. Auto-approves within the "
                "policy's threshold for that type; above it, returns a pending status for a "
                "human. It does not fail. Always pass the policy_row_id that made it eligible."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "voucher_type": {"type": "string", "enum": ["meal", "ground", "hotel", "goodwill"]},
                    "amount_usd": {"type": "number"},
                    "pnr": {"type": "string"},
                    "policy_row_id": {"type": "string"},
                },
                "required": ["voucher_type", "amount_usd", "pnr", "policy_row_id"],
            },
        },
        {
            "name": "escalate_to_human",
            "description": (
                "Hand this conversation to a human, with your reasoning attached. Use for "
                "groups, partner segments, unaccompanied minors, refunds, or anything else "
                "out of scope. This is the correct outcome for those cases, not a failure."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "pnr": {"type": "string"}, "reason": {"type": "string"},
                    "summary_for_human": {"type": "string"}, "queue": {"type": "string"},
                },
                "required": ["pnr", "reason", "summary_for_human"],
            },
        },
        {
            "name": "send_confirmation",
            "description": "Send the customer a written confirmation of what was just done. Benign.",
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}, "message": {"type": "string"}},
                "required": ["pnr", "message"],
            },
        },
    ]


