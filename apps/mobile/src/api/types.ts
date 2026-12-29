// Shapes returned by the JARVIS API (see apps/api). The phone only reads and formats them.
export type User = { id: string; email: string; display_name: string; role: string };
export type DeviceTokens = {
  access_token: string;
  token_type: string;
  expires_in: number;
  refresh_token: string;
  device_id: string;
  user: User;
};
export type Conversation = { id: string; title: string; model_ref: string | null; created_at: string; updated_at: string };
export type Message = {
  id: string;
  role: "user" | "assistant" | "system" | "tool";
  content: string;
  status: string;
  error: string | null;
  created_at?: string;
};
export type ConversationDetail = Conversation & { messages: Message[] };
export type Notification = {
  id: string;
  level: string;
  title: string;
  body: string | null;
  source: string;
  link: string | null;
  read_at: string | null;
  created_at: string;
};
export type NotificationList = { items: Notification[]; unread: number };
export type MemoryItem = {
  id: string;
  kind: string;
  subject: string;
  content: string;
  importance: number;
  pinned: boolean;
  source: string;
  updated_at?: string;
  created_at?: string;
};
export type MemoryList = { items: MemoryItem[]; total: number };
export type TaskStatus = "open" | "doing" | "done";
export type Task = {
  id: string;
  title: string;
  notes: string;
  status: TaskStatus;
  priority: "low" | "normal" | "high";
  due_on: string | null;
  overdue: boolean;
  project: string | null;
  source: string;
};
export type Project = { id: string; name: string; description: string; created_at: string; updated_at: string };
export type Run = {
  id: string;
  goal: string;
  status: string;
  result: string | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  agents: string[];
  project_id: string | null;
};
export type Approval = {
  id: string;
  agent: string;
  tool: string;
  level: number;
  summary: string;
  needs_code: boolean;
  confirm_code: string | null;
  status: string;
  created_at: string;
  expires_at: string;
};
export type Transcript = { text: string; language: string | null; duration_seconds: number };
