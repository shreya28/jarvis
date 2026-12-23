import type { ReactNode } from "react";
import { ChatWorkspace } from "@/components/chat/workspace";

export const metadata = { title: "Conversations" };

/** The workspace lives in the layout so it stays mounted (and keeps streaming) while the URL changes. */
export default function ConversationsLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <ChatWorkspace />
      {children}
    </>
  );
}
