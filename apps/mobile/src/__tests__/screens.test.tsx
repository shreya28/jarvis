import { fireEvent, render, screen, waitFor } from "@testing-library/react-native";
import { Alert } from "react-native";
import { AgentsScreen } from "../screens/AgentsScreen";
import { ChatScreen } from "../screens/ChatScreen";
import { HomeScreen } from "../screens/HomeScreen";
import { PairScreen } from "../screens/PairScreen";
import { TasksScreen } from "../screens/TasksScreen";

// Screens get their API and mockSession from the provider; here both are fakes.
const mockApi = {
  conversations: { list: jest.fn(), get: jest.fn(), create: jest.fn(), send: jest.fn() },
  voice: { transcribe: jest.fn(), speak: jest.fn() },
  notifications: { list: jest.fn(), read: jest.fn(), readAll: jest.fn() },
  memory: { list: jest.fn(), create: jest.fn() },
  tasks: { list: jest.fn(), create: jest.fn(), setStatus: jest.fn() },
  projects: { list: jest.fn() },
  agents: { runs: jest.fn(), approvals: jest.fn(), approve: jest.fn(), reject: jest.fn() },
} as unknown as Record<string, Record<string, jest.Mock>>;
const mockSession = {
  status: "ready",
  server: "http://127.0.0.1:8040",
  user: null,
  api: mockApi,
  client: null,
  prefs: { speakReplies: false, backgroundChecks: false, biometricLock: false },
  pair: jest.fn(),
  unpair: jest.fn(),
  unlock: jest.fn(),
  updatePrefs: jest.fn(),
  defaultDeviceName: "Pixel 8",
};
jest.mock("../state/session", () => ({
  useSession: () => mockSession,
  useApi: () => mockSession.api,
}));

const iso = new Date().toISOString();
beforeEach(() => jest.clearAllMocks());

describe("PairScreen", () => {
  it("pairs with the typed address, code and name", async () => {
    mockSession.pair.mockResolvedValueOnce(undefined);
    await render(<PairScreen />);
    await fireEvent.changeText(screen.getByLabelText("Pairing code"), "abcde-fghjk");
    await fireEvent.press(screen.getByRole("button", { name: "Pair" }));
    await waitFor(() => expect(mockSession.pair).toHaveBeenCalledWith("http://127.0.0.1:8040", "abcde-fghjk", "Pixel 8"));
  });
  it("shows why pairing failed", async () => {
    mockSession.pair.mockRejectedValueOnce(new Error("That pairing code is wrong or has expired."));
    await render(<PairScreen />);
    await fireEvent.changeText(screen.getByLabelText("Pairing code"), "x");
    await fireEvent.press(screen.getByRole("button", { name: "Pair" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/wrong or has expired/);
  });
  it("keeps Pair disabled until a code is typed", async () => {
    await render(<PairScreen />);
    expect(screen.getByRole("button", { name: "Pair" })).toBeDisabled();
  });
});

describe("HomeScreen", () => {
  it("offers to continue the latest conversation and counts what needs attention", async () => {
    mockApi.conversations.list.mockResolvedValue([{ id: "c1", title: "Viva plan", model_ref: null, created_at: iso, updated_at: iso }]);
    mockApi.agents.runs.mockResolvedValue({ items: [{ id: "r1", goal: "g", status: "running", result: null, error: null, created_at: iso, finished_at: null, agents: [], project_id: null }] });
    mockApi.agents.approvals.mockResolvedValue({ items: [], pending: 2 });
    mockApi.tasks.list.mockResolvedValue([{ id: "t1", title: "x", notes: "", status: "open", priority: "normal", due_on: "2026-01-01", overdue: true, project: null, source: "manual" }]);
    mockApi.notifications.list.mockResolvedValue({ items: [], unread: 4 });
    const go = jest.fn();
    await render(<HomeScreen go={go} />);
    await fireEvent.press(await screen.findByRole("button", { name: "Continue conversation: Viva plan" }));
    expect(go).toHaveBeenCalledWith({ name: "chat", conversationId: "c1" });
    expect(screen.getByRole("button", { name: "Agents running: 1" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Approvals waiting: 2" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Tasks overdue: 1" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Unread: 4" })).toBeTruthy();
  });
});

describe("ChatScreen", () => {
  it("creates a conversation, shows the streamed reply and the final text", async () => {
    mockApi.conversations.create.mockResolvedValue({ id: "c9", title: "New conversation", model_ref: null, created_at: iso, updated_at: iso });
    mockApi.conversations.send.mockImplementation(async (_id: string, _c: string, h: { onDelta: (t: string) => void; onMeta?: (m: { conversation_id: string; title: string }) => void }) => {
      h.onMeta?.({ conversation_id: "c9", title: "Rain" });
      h.onDelta("Harvest ");
      h.onDelta("rain.");
      return { id: "m1", role: "assistant", content: "Harvest rain.", status: "complete", error: null };
    });
    await render(<ChatScreen conversationId={null} go={jest.fn()} />);
    await fireEvent.changeText(screen.getByLabelText("Message JARVIS"), "How do I save water?");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByLabelText("JARVIS: Harvest rain.")).toBeTruthy();
    expect(mockApi.conversations.send).toHaveBeenCalledWith("c9", "How do I save water?", expect.any(Object));
    expect(screen.getByText("Rain")).toBeTruthy();
  });
  it("puts the text back and explains when sending fails", async () => {
    mockApi.conversations.get.mockResolvedValue({ id: "c1", title: "T", model_ref: null, created_at: iso, updated_at: iso, messages: [] });
    mockApi.conversations.send.mockRejectedValue(new Error("Too many messages. Wait a minute and try again."));
    await render(<ChatScreen conversationId="c1" go={jest.fn()} />);
    await waitFor(() => expect(mockApi.conversations.get).toHaveBeenCalled());
    await fireEvent.changeText(await screen.findByLabelText("Message JARVIS"), "hello");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Too many messages/);
    expect(screen.getByLabelText("Message JARVIS").props.value).toBe("hello");
  });
  it("transcribes a voice question and sends it", async () => {
    mockApi.conversations.get.mockResolvedValue({ id: "c1", title: "T", model_ref: null, created_at: iso, updated_at: iso, messages: [] });
    mockApi.voice.transcribe.mockResolvedValue({ text: "What is on today?", language: "en", duration_seconds: 2 });
    mockApi.conversations.send.mockResolvedValue({ id: "m2", role: "assistant", content: "Two meetings.", status: "complete", error: null });
    const realNow = Date.now;
    let now = 1_000_000;
    Date.now = () => now;
    try {
      await render(<ChatScreen conversationId="c1" go={jest.fn()} />);
      await fireEvent.press(await screen.findByRole("button", { name: "Speak to JARVIS" }));
      expect(await screen.findByText("● Listening")).toBeTruthy();
      now += 2000;
      await fireEvent.press(screen.getByRole("button", { name: "Stop listening and send" }));
      await waitFor(() => expect(mockApi.conversations.send).toHaveBeenCalledWith("c1", "What is on today?", expect.any(Object)));
      expect(mockApi.voice.transcribe).toHaveBeenCalledWith(expect.any(Uint8Array), "audio/mp4");
    } finally {
      Date.now = realNow;
    }
  });
});

describe("TasksScreen", () => {
  it("adds a task with a checked due date and moves tasks along", async () => {
    mockApi.tasks.list.mockResolvedValue([{ id: "t1", title: "Slides", notes: "", status: "open", priority: "high", due_on: null, overdue: false, project: null, source: "manual" }]);
    mockApi.tasks.create.mockResolvedValue({});
    mockApi.tasks.setStatus.mockResolvedValue({});
    await render(<TasksScreen />);
    expect(await screen.findByText("Slides")).toBeTruthy();
    await fireEvent.changeText(screen.getByLabelText("New task"), "Book lab");
    await fireEvent.changeText(screen.getByLabelText("Due (optional)"), "2027-02-30");
    await fireEvent.press(screen.getByRole("button", { name: "Add task" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/does not exist/);
    expect(mockApi.tasks.create).not.toHaveBeenCalled();
    await fireEvent.changeText(screen.getByLabelText("Due (optional)"), "2027-02-03");
    await fireEvent.press(screen.getByRole("button", { name: "Add task" }));
    await waitFor(() => expect(mockApi.tasks.create).toHaveBeenCalledWith({ title: "Book lab", priority: "normal", due_on: "2027-02-03" }));
    await fireEvent.press(screen.getByRole("button", { name: 'Mark "Slides" as Doing' }));
    await waitFor(() => expect(mockApi.tasks.setStatus).toHaveBeenCalledWith("t1", "doing"));
  });
});

describe("AgentsScreen approvals", () => {
  const approval = {
    id: "a1",
    agent: "career",
    tool: "career_send",
    level: 4,
    summary: "Send the application",
    needs_code: true,
    confirm_code: "K7Q2",
    status: "pending",
    created_at: iso,
    expires_at: iso,
  };
  it("needs the code typed back and a confirmation before approving", async () => {
    mockApi.agents.runs.mockResolvedValue({ items: [] });
    mockApi.agents.approvals.mockResolvedValue({ items: [approval], pending: 1 });
    mockApi.agents.approve.mockResolvedValue({});
    const alert = jest.spyOn(Alert, "alert").mockImplementation((_t, _m, buttons) => {
      buttons?.find((b) => b.text === "Approve")?.onPress?.();
    });
    await render(<AgentsScreen go={jest.fn()} />);
    await fireEvent.press(screen.getByRole("tab", { name: "Approvals" }));
    const approve = await screen.findByRole("button", { name: "Approve" });
    expect(approve).toBeDisabled();
    await fireEvent.changeText(screen.getByLabelText("Type K7Q2 to confirm"), "k7q2");
    await fireEvent.press(screen.getByRole("button", { name: "Approve" }));
    expect(alert).toHaveBeenCalledWith("Approve this?", expect.stringContaining("High impact"), expect.any(Array));
    await waitFor(() => expect(mockApi.agents.approve).toHaveBeenCalledWith("a1", "k7q2"));
    alert.mockRestore();
  });
  it("does nothing when the confirmation is cancelled", async () => {
    mockApi.agents.runs.mockResolvedValue({ items: [] });
    mockApi.agents.approvals.mockResolvedValue({ items: [{ ...approval, needs_code: false, confirm_code: null, level: 3 }], pending: 1 });
    const alert = jest.spyOn(Alert, "alert").mockImplementation(() => undefined);
    await render(<AgentsScreen go={jest.fn()} />);
    await fireEvent.press(screen.getByRole("tab", { name: "Approvals" }));
    await fireEvent.press(await screen.findByRole("button", { name: "Reject" }));
    expect(alert).toHaveBeenCalled();
    expect(mockApi.agents.reject).not.toHaveBeenCalled();
    alert.mockRestore();
  });
});
