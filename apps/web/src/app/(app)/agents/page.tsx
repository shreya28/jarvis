import { Bot } from "lucide-react";
import { ComingUp } from "@/components/coming-up";

export const metadata = { title: "Agents" };

export default function AgentsPage() {
  return (
    <ComingUp
      title="Agents"
      description="Specialised agents that plan and carry out multi-step work for you."
      phase={6}
      icon={<Bot className="size-5" aria-hidden />}
      points={[
        "A registry showing every agent, what it may access and its permission level (L1 read-only to L4 needs your approval).",
        "Live view of each run: steps, tool calls, approvals waiting on you, and results.",
        "Risky actions such as sending, buying or deleting always pause for your confirmation.",
      ]}
    />
  );
}
