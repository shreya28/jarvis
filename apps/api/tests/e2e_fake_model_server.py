"""TEST-ONLY stand-in for an Ollama server, used by the browser (E2E) tests and CI.

It is NOT a language model: it returns scripted replies so tests are deterministic and need no GPU,
no model download and no API key. JARVIS talks to it exactly as it talks to a real Ollama.

    python tests/e2e_fake_model_server.py 11500

Replies:
  * "slow ..."           → streams 40 words, 150 ms apart (lets tests press Stop mid-reply)
  * "what time is it"    → asks to call the get_current_time tool first, then answers
  * anything else        → "Echo: <your message>" in a few chunks

Agents (Phase 6), recognised by their system prompt:
  * planner              → a goal with "forget" becomes one Memory Agent step; anything else becomes
                           Research + Productivity in parallel, then Document using both results
  * Memory Agent         → asks for forget_memory (L3, needs approval), then reports
  * Productivity Agent   → calls create_reminder (L2), then reports (after 8 s when the goal says
                           "slowly", so fault tests can kill the API between the change and the report)
  * other agents         → a short structured result; QA review approves; the summary says "Done"

Workspace (Phase 8), when the planner or agent is told it works in a "Workspace project":
  * planner              → Coding Agent (calc.py + its test, then runs the tests), then Document Agent
  * Coding Agent         → write_file calc.py, write_file test_calc.py (L2), run_command pytest (L3, waits
                           for approval), then reports
  * Document Agent       → write_file README.md, then reports

Forge (Phase 9), role agents recognised by "You are the Forge <Role> of JARVIS": the scripted temperature
converter build in tests/forge_script.py (a deliberate first-round bug, a fix round, two milestones).
"""

from __future__ import annotations

import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

try:  # run as a script from tests/ (E2E) or imported as tests.e2e_fake_model_server
    from forge_script import forge_reply
except ImportError:  # pragma: no cover
    from tests.forge_script import forge_reply

MODEL = "e2e-scripted-model"
CALC = "def add(a: int, b: int) -> int:\n    return a + b\n"
CALC_TEST = "from calc import add\n\n\ndef test_add() -> None:\n    assert add(2, 3) == 5\n"
README = "# Calculator\n\n`add(a, b)` returns the sum of two numbers. Run the tests with `pytest`.\n"


# Checkpoint 10: a page for the Browser agent, served by this test server so nothing leaves the machine.
NOTES_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Sample notes</title></head><body>
<h1>Sample notes</h1><label for="note">Note</label><input id="note">
<button type="button"
  onclick="document.getElementById('out').textContent='Saved: '+note.value">Add note</button>
<p id="out">Nothing saved</p></body></html>"""


def ref_of(observation: dict[str, Any], label: str) -> int:
    for item in observation.get("elements") or []:
        if item.get("label") == label:
            return int(item["ref"])
    return 1


def chunk(delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_: Any) -> None:  # keep test output quiet
        pass

    def _json(self, body: dict[str, Any], status: int = 200) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path == "/api/tags":
            self._json({"models": [{"name": MODEL, "capabilities": ["completion", "tools"]}]})
        elif self.path == "/v1/models":
            self._json({"data": [{"id": MODEL}]})
        elif self.path == "/e2e/notes":
            raw = NOTES_PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            self._json({"error": "not found"}, 404)
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
        messages = body.get("messages", [])
        last = messages[-1] if messages else {}
        user_text = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def send(obj: dict[str, Any], delay: float = 0.0) -> None:
            if delay:
                time.sleep(delay)
            self.wfile.write(f"data: {json.dumps(obj)}\n\n".encode())
            self.wfile.flush()

        system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "") or ""

        def say(text: str) -> None:
            send(chunk({"content": text}))
            send(chunk({}, "stop"))

        def call(name: str, args: dict[str, Any]) -> None:
            fn = {"name": name, "arguments": json.dumps(args)}
            send(chunk({"tool_calls": [{"index": 0, "id": f"call_{name}", "function": fn}]}))
            send(chunk({}, "tool_calls"))

        def result(summary: str, text: str = "") -> None:
            say(json.dumps({"summary": summary, "result": text or summary, "handoff": ""}))

        agent = re.match(r"You are the (\w+) Agent of JARVIS, a personal", system)
        after_tool = last.get("role") == "tool"
        # Planners get the project in the goal; agents get it in their system prompt.
        in_project = "Workspace project" in user_text or "Workspace project" in system
        tools_done = sum(1 for m in messages if m.get("role") == "tool")

        try:
            lowered = user_text.lower()
            forge = forge_reply(system, user_text, tools_done)
            if forge is not None:
                if forge[0] == "say":
                    say(forge[1])
                else:
                    call(forge[1], forge[2])  # type: ignore[misc]
            elif system.startswith("You are the planner") and in_project:
                steps = [
                    {
                        "id": "s1",
                        "agent": "coding",
                        "task": "Write add(a, b) in calc.py with a pytest test, then run the tests.",
                    },
                    {
                        "id": "s2",
                        "agent": "document",
                        "task": "Write README.md for the calculator.",
                        "depends_on": ["s1"],
                    },
                ]
                say(json.dumps({"steps": steps}))
            elif agent and in_project and agent.group(1) == "Coding":
                if tools_done == 0:
                    call("write_file", {"path": "calc.py", "content": CALC})
                elif tools_done == 1:
                    call("write_file", {"path": "test_calc.py", "content": CALC_TEST})
                elif tools_done == 2:
                    call("run_command", {"command": "pytest -q -p no:cacheprovider"})
                else:
                    result("calc.py and test_calc.py are written; the test run result is in the timeline.")
            elif agent and in_project and agent.group(1) == "Document":
                if tools_done == 0:
                    call("write_file", {"path": "README.md", "content": README})
                else:
                    result("README.md written.")
            elif system.startswith("You are the planner") and "notes page" in lowered:
                task = "Save 'Buy milk' on the sample notes page."
                steps = [{"id": "s1", "agent": "browser", "task": task}]
                say(json.dumps({"steps": steps}))
            elif agent and agent.group(1) == "Browser":
                page = f"http://127.0.0.1:{self.server.server_address[1]}/e2e/notes"
                seen = json.loads(last.get("content") or "{}") if after_tool else {}
                if tools_done == 0:
                    call("browser_open", {"url": page, "expect": {"title_contains": "Sample notes"}})
                elif tools_done == 1:
                    expect = {"value_equals": "Buy milk"}
                    args = {"ref": ref_of(seen, "Note"), "text": "Buy milk", "expect": expect}
                    call("browser_type", args)
                elif tools_done == 2:
                    args = {"ref": ref_of(seen, "Add note"), "expect": {"text_present": "Saved: Buy milk"}}
                    call("browser_click", args)
                else:
                    result("Saved “Buy milk” on the notes page; the check passed.")
            elif system.startswith("You are the planner"):
                if "forget" in lowered:
                    steps = [{"id": "s1", "agent": "memory", "task": "Forget the owner's home city."}]
                else:
                    steps = [
                        {"id": "s1", "agent": "research", "task": "Compare morning and evening workouts."},
                        {
                            "id": "s2",
                            "agent": "productivity",
                            "task": "Set a reminder for the first workout.",
                        },
                        {
                            "id": "s3",
                            "agent": "document",
                            "task": "Write a one-week plan.",
                            "depends_on": ["s1", "s2"],
                        },
                    ]
                say(json.dumps({"steps": steps}))
            elif system.startswith("You are the QA Agent of JARVIS.\nReview"):
                say(json.dumps({"approved": True, "issues": [], "notes": "The plan answers the goal."}))
            elif system.startswith("You are the Core Agent of JARVIS.\nWrite the final answer"):
                if "calculator" in lowered:
                    say("**Done.** calc.py, its test and the README are in the project.")
                elif "notes page" in lowered:
                    say("**Done.** The note is saved on the page, and the browser checked it.")
                else:
                    say("**Done.** Your week is planned and the reminder is set.")
            elif agent and agent.group(1) == "Memory":
                if after_tool:
                    result("Asked to delete the home city memory; waiting for approval.")
                else:
                    call("forget_memory", {"subject": "home city"})
            elif agent and agent.group(1) == "Productivity":
                if after_tool:
                    if "slowly" in system.lower():
                        # Fault tests kill the API here: the reminder exists, the step is not finished.
                        time.sleep(8)
                    result("Reminder set for Monday 7 am.")
                else:
                    call("create_reminder", {"title": "Morning workout", "body": "Monday 7 am"})
            elif agent:
                result(
                    f"{agent.group(1)} Agent finished its part.", f"Notes from the {agent.group(1)} Agent."
                )
            elif system.startswith("You are a careful research assistant"):
                # Research reports (Phase 16): one real citation, one to a source that does not exist (JARVIS
                # must remove it) and one invented quote (JARVIS must flag it).
                text = (
                    "## Findings\n\nHarvesting lowered household water use [1]. A further study agrees [7]. "
                    '"Every home saved two lakh litres" [1].'
                )
                send(chunk({"content": text}))
                send(chunk({}, "stop"))
            elif system.startswith("You extract durable facts"):
                # Memory extraction: "I live in X" becomes a fact; anything else teaches nothing.
                found = re.search(r"\bi live in ([A-Za-z ]+)", user_text, re.IGNORECASE)
                memories = []
                if found:
                    city = found.group(1).strip()
                    memories = [
                        {
                            "kind": "fact",
                            "subject": "home city",
                            "content": f"Lives in {city}.",
                            "entities": [{"name": city, "type": "place", "relation": "lives in"}],
                        }
                    ]
                send(chunk({"content": json.dumps({"memories": memories})}))
                send(chunk({}, "stop"))
            elif "where do i live" in lowered:
                # Answer only from what the API put in the system prompt as memory.
                known = re.search(r"\(fact\) home city: (.+)", system)
                send(chunk({"content": f"You told me: {known.group(1)}" if known else "I don't know yet."}))
                send(chunk({}, "stop"))
            elif "what time is it" in lowered and last.get("role") != "tool":
                send(
                    chunk(
                        {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_e2e",
                                    "function": {"name": "get_current_time", "arguments": "{}"},
                                }
                            ]
                        }
                    )
                )
                send(chunk({}, "tool_calls"))
            elif "what time is it" in lowered:
                send(chunk({"content": "The tool says it is **now**."}))
                send(chunk({}, "stop"))
            elif lowered.startswith("slow"):
                for i in range(40):
                    send(chunk({"content": f"word{i} "}), delay=0.15)
                send(chunk({}, "stop"))
            else:
                reply = f"Echo: {user_text}"
                for i in range(0, len(reply), 5):
                    send(chunk({"content": reply[i : i + 5]}), delay=0.02)
                send(chunk({}, "stop"))
            send({"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 7}})
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the client stopped the reply


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 11500
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
