import { Brain } from "lucide-react";
import { ComingUp } from "@/components/coming-up";

export const metadata = { title: "Memory" };

export default function MemoryPage() {
  return (
    <ComingUp
      title="Memory"
      description="What JARVIS remembers about you, and full control over it."
      phase={5}
      icon={<Brain className="size-5" aria-hidden />}
      points={[
        "Facts, preferences and past conversations stored on your server, encrypted at rest.",
        "See where each memory came from, edit it, or delete it for good.",
        "Search by meaning as well as by keyword.",
      ]}
    />
  );
}
