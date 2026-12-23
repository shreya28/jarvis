import { MessagesSquare } from "lucide-react";
import { ComingUp } from "@/components/coming-up";

export const metadata = { title: "Conversations" };

export default function ConversationsPage() {
  return (
    <ComingUp
      title="Conversations"
      description="Talk to JARVIS in text, with answers streamed as they are written."
      phase={3}
      icon={<MessagesSquare className="size-5" aria-hidden />}
      points={[
        "Local models through Ollama by default; Gemini, OpenRouter and Grok when you add your own keys.",
        "Automatic fallback when a provider is unavailable, with token and cost tracking per message.",
        "Conversation history saved on your server, searchable and deletable.",
      ]}
    />
  );
}
