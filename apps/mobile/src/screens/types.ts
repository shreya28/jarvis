export type Route =
  | { name: "home" }
  | { name: "chat"; conversationId?: string | null }
  | { name: "tasks" }
  | { name: "memory" }
  | { name: "agents"; projectId?: string; projectName?: string }
  | { name: "notifications" }
  | { name: "settings" };

export type Go = (route: Route) => void;
