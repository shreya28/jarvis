"""The permission gateway: the only way an agent's tool call runs.

Decision for a requested call (agent, tool, arguments):
  deny      - unknown tool, not one of this agent's tools, above the agent's max level, integration not
              built (`blocked`), or arguments with sensitive data (passwords, PINs, OTPs, account numbers)
  allow     - L1 (read-only) always; L2 (reversible) when the owner allows agents to make reversible changes
  approval  - L3 (destructive/sensitive) always; L4 (financial or external submission) always, and approving
              it needs the one-off confirmation code shown with it, so it can never be a single careless click

An approval is bound to a SHA-256 hash of the tool name and the exact arguments. It can only be executed
once (an atomic status change), only before it expires, and only if the stored action still matches its
hash. Agents have no route to approve anything: only the signed-in owner can, through the API.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.errors import Conflict, JarvisError
from jarvis.core.logging import get_logger
from jarvis.modules.agents.models import Approval
from jarvis.modules.agents.registry import AgentSpec
from jarvis.modules.audit import service as audit
from jarvis.modules.llm.tools import TOOLS, ToolContext, run_tool
from jarvis.modules.memory.service import sensitive_reason

log = get_logger(__name__)

APPROVAL_TTL = timedelta(hours=24)
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I


class ConfirmationRequired(JarvisError):
    status, code, title = 422, "confirmation-required", "Type the confirmation code to approve"


@dataclass(frozen=True, slots=True)
class Decision:
    outcome: Literal["allow", "approval", "deny"]
    level: int
    reason: str


# Record ids and commit SHAs are not card or account numbers, but often hold 10+ digits in a row.
_IDS = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b|\b[0-9a-f]{40}\b"
)


def authorize(
    agent: AgentSpec,
    tool_name: str,
    args: dict[str, Any],
    *,
    auto_reversible: bool,
    level: int | None = None,
) -> Decision:
    """`level`: the level judged on the real target by the tool's `assess` hook (never below its own)."""
    tool = TOOLS.get(tool_name)
    if tool is None:
        return Decision("deny", 0, f"There is no tool called '{tool_name}'.")
    effective = max(tool.level, level or 0)
    if tool_name not in agent.tools:
        return Decision("deny", effective, f"The {agent.title} is not allowed to use '{tool_name}'.")
    if effective > agent.max_level:
        return Decision(
            "deny",
            effective,
            f"'{tool_name}' is level {effective} here; the {agent.title} may go up to L{agent.max_level}.",
        )
    if tool.blocked is not None:
        return Decision("deny", effective, f"Not available: {tool.blocked}")
    if effective >= 2:
        # Only what the agent wrote is checked. "_" keys are bound by the tool from the real target (the
        # orchestrator drops any the model sends): a 40-character commit SHA often has 10+ digits in a row.
        written = {k: v for k, v in args.items() if not k.startswith("_")}
        why = sensitive_reason(_IDS.sub("", json.dumps(written, ensure_ascii=False)))
        if why:
            return Decision("deny", effective, f"Refused by security policy: {why}.")
    if effective == 1:
        return Decision("allow", 1, "Read-only.")
    if effective == 2 and auto_reversible:
        return Decision("allow", 2, "Reversible; you allow agents to make reversible changes.")
    return Decision("approval", effective, "Needs your approval.")


def args_hash(tool: str, args: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"tool": tool, "args": args}, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


async def request_approval(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    agent: str,
    tool: str,
    args: dict[str, Any],
    run_id: uuid.UUID | None = None,
    step_id: uuid.UUID | None = None,
    level: int | None = None,
) -> Approval:
    spec = TOOLS[tool]
    effective = max(spec.level, level or 0)
    summary = (spec.summarize(args) or f"Run {tool}")[:300]
    approval = Approval(
        id=uuid.uuid4(),
        user_id=user_id,
        run_id=run_id,
        step_id=step_id,
        agent=agent,
        tool=tool,
        arguments=args,
        args_hash=args_hash(tool, args),
        level=effective,
        summary=summary,
        confirm_code="".join(secrets.choice(_CODE_ALPHABET) for _ in range(6)) if effective >= 4 else None,
        status="pending",
        expires_at=datetime.now(UTC) + APPROVAL_TTL,
    )
    session.add(approval)
    audit.record(
        session,
        "approval.requested",
        user_id,
        approval_id=str(approval.id),
        agent=agent,
        tool=tool,
        level=spec.level,
    )
    await session.flush()
    return approval


async def expire_stale(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(
        update(Approval)
        .where(
            Approval.user_id == user_id,
            Approval.status == "pending",
            Approval.expires_at <= datetime.now(UTC),
        )
        .values(status="expired")
    )


async def decide(
    session: AsyncSession, approval: Approval, *, approve: bool, confirm: str | None = None
) -> Approval:
    """The owner's decision. Raises Conflict if it was already decided or has expired."""
    if approval.status == "pending" and approval.expires_at <= datetime.now(UTC):
        approval.status = "expired"
        await session.flush()
    if approval.status != "pending":
        raise Conflict(f"This request is already {approval.status}.")
    if (
        approve
        and approval.confirm_code is not None
        and (confirm or "").strip().upper() != approval.confirm_code
    ):
        raise ConfirmationRequired(
            "This is a financial or external action: type the confirmation code shown with it to approve."
        )
    approval.status = "approved" if approve else "rejected"
    approval.decided_at = datetime.now(UTC)
    audit.record(
        session,
        "approval.approved" if approve else "approval.rejected",
        approval.user_id,
        approval_id=str(approval.id),
        tool=approval.tool,
        level=approval.level,
    )
    await session.flush()
    return approval


async def execute_approved(
    session: AsyncSession, approval_id: uuid.UUID, ctx: ToolContext
) -> tuple[bool, dict[str, Any]]:
    """Run an approved action exactly once. Refuses anything not approved, expired, already used or "
    "altered."""
    claimed = (
        await session.execute(
            update(Approval)
            .where(
                Approval.id == approval_id,
                Approval.user_id == ctx.user_id,
                Approval.status == "approved",
                Approval.expires_at > datetime.now(UTC),
            )
            .values(status="executing")
            .returning(Approval.id)
        )
    ).scalar_one_or_none()
    await session.commit()
    if claimed is None:
        return False, {"error": "Not approved, expired or already used."}
    approval = (await session.execute(select(Approval).where(Approval.id == approval_id))).scalar_one()
    await session.refresh(approval)
    if args_hash(approval.tool, approval.arguments) != approval.args_hash:
        approval.status = "failed"
        approval.result = {"error": "The stored action does not match what was approved."}
        audit.record(session, "approval.tampered", ctx.user_id, approval_id=str(approval.id))
        await session.commit()
        return False, approval.result
    ok, result = await run_tool(
        ctx, approval.tool, json.dumps(approval.arguments), cleared_level=approval.level, assessed=True
    )
    approval = (await session.execute(select(Approval).where(Approval.id == approval_id))).scalar_one()
    approval.status = "executed" if ok and "error" not in result else "failed"
    approval.result = result
    approval.executed_at = datetime.now(UTC)
    audit.record(
        session, "approval.executed", ctx.user_id, approval_id=str(approval.id), tool=approval.tool, ok=ok
    )
    await session.commit()
    return approval.status == "executed", result
