import { useEffect, useRef, useState } from "react";
import { FlatList, KeyboardAvoidingView, Platform, Pressable, RefreshControl, StyleSheet, Text, TextInput, View } from "react-native";
import type { Message } from "../api/types";
import { relativeTime } from "../lib/format";
import { playReply } from "../lib/voice";
import { useApi, useSession } from "../state/session";
import { Body, Button, Card, ErrorBox, Loading, Title } from "../ui/kit";
import { useTheme } from "../ui/theme";
import { useLoad } from "../ui/useLoad";
import type { Go } from "./types";
import { VoiceButton } from "./VoiceButton";

export function ChatScreen({ conversationId, go }: { conversationId?: string | null; go: Go }) {
  if (conversationId !== undefined) return <Thread key={conversationId ?? "new"} initialId={conversationId} go={go} />;
  return <ConversationList go={go} />;
}

function ConversationList({ go }: { go: Go }) {
  const t = useTheme();
  const api = useApi();
  const list = useLoad(() => api.conversations.list(50));
  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <View style={s.head}>
        <Title>Chat</Title>
        <Button label="New chat" onPress={() => go({ name: "chat", conversationId: null })} />
      </View>
      {list.status === "loading" && <Loading />}
      {list.status === "error" && <ErrorBox message={list.error.message} />}
      {list.status === "ready" && (
        <FlatList
          data={list.data}
          keyExtractor={(c) => c.id}
          contentContainerStyle={s.listPad}
          refreshControl={<RefreshControl refreshing={list.refreshing} onRefresh={() => void list.reload()} />}
          ListEmptyComponent={<Body muted>No conversations yet.</Body>}
          renderItem={({ item }) => (
            <Pressable accessibilityRole="button" onPress={() => go({ name: "chat", conversationId: item.id })}>
              <Card>
                <Text style={{ color: t.ink, fontWeight: "600" }} numberOfLines={1}>
                  {item.title}
                </Text>
                <Body muted>{relativeTime(item.updated_at)}</Body>
              </Card>
            </Pressable>
          )}
        />
      )}
    </View>
  );
}

type Shown = Pick<Message, "id" | "role" | "content" | "status" | "error">;

function Thread({ initialId, go }: { initialId: string | null; go: Go }) {
  const t = useTheme();
  const api = useApi();
  const { prefs } = useSession();
  const [id, setId] = useState<string | null>(initialId);
  const [title, setTitle] = useState("New conversation");
  const [messages, setMessages] = useState<Shown[]>([]);
  const [loading, setLoading] = useState(initialId !== null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [tool, setTool] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const listRef = useRef<FlatList<Shown>>(null);

  useEffect(() => {
    if (!initialId) return;
    void (async () => {
      try {
        const detail = await api.conversations.get(initialId);
        setTitle(detail.title);
        setMessages(detail.messages.filter((m) => m.role === "user" || m.role === "assistant"));
      } catch (e) {
        setError(e instanceof Error ? e.message : "Could not open the conversation.");
      } finally {
        setLoading(false);
      }
    })();
  }, [api, initialId]);

  const send = async (text: string, spoken: boolean) => {
    const content = text.trim();
    if (!content || sending) return;
    setSending(true);
    setError(null);
    setDraft("");
    const pendingId = `pending-${Date.now()}`;
    setMessages((m) => [
      ...m,
      { id: `${pendingId}-u`, role: "user", content, status: "complete", error: null },
      { id: pendingId, role: "assistant", content: "", status: "streaming", error: null },
    ]);
    try {
      let convo = id;
      if (!convo) {
        convo = (await api.conversations.create()).id;
        setId(convo);
      }
      const final = await api.conversations.send(convo, content, {
        onMeta: (meta) => setTitle(meta.title),
        onDelta: (d) => setMessages((m) => m.map((x) => (x.id === pendingId ? { ...x, content: x.content + d } : x))),
        onTool: (name) => setTool(name),
      });
      setMessages((m) => m.map((x) => (x.id === pendingId ? final : x)));
      if (spoken && prefs.speakReplies && final.status === "complete" && final.content) {
        try {
          await playReply(await api.voice.speak(final.content));
        } catch {
          // Reading aloud is a bonus; the reply is on screen either way.
        }
      }
    } catch (e) {
      setMessages((m) => m.filter((x) => x.id !== pendingId));
      setError(e instanceof Error ? e.message : "Sending failed.");
      setDraft(content);
    } finally {
      setSending(false);
      setTool(null);
    }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: t.bg }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <View style={s.head}>
        <Pressable accessibilityRole="button" accessibilityLabel="Back to conversations" onPress={() => go({ name: "chat" })} hitSlop={12}>
          <Text style={{ color: t.accent, fontSize: 16 }}>‹ Chats</Text>
        </Pressable>
        <Text style={[s.threadTitle, { color: t.ink }]} numberOfLines={1}>
          {title}
        </Text>
      </View>
      {loading ? (
        <Loading />
      ) : (
        <FlatList
          ref={listRef}
          data={messages}
          keyExtractor={(m) => m.id}
          contentContainerStyle={s.listPad}
          onContentSizeChange={() => listRef.current?.scrollToEnd({ animated: true })}
          ListEmptyComponent={<Body muted>Ask anything. JARVIS answers from your computer.</Body>}
          renderItem={({ item }) => <Bubble m={item} />}
        />
      )}
      {tool ? <Body muted style={s.tool}>Using {tool.replace(/_/g, " ")}…</Body> : null}
      {error ? (
        <View style={s.errorPad}>
          <ErrorBox message={error} />
        </View>
      ) : null}
      <View style={[s.composer, { borderColor: t.border }]}>
        <VoiceButton disabled={sending} onText={(text) => void send(text, true)} onError={setError} />
        <TextInput
          accessibilityLabel="Message JARVIS"
          placeholder="Message JARVIS"
          placeholderTextColor={t.muted}
          value={draft}
          onChangeText={setDraft}
          multiline
          style={[s.input, { color: t.ink, borderColor: t.border }]}
        />
        <Button label="Send" onPress={() => void send(draft, false)} busy={sending} disabled={!draft.trim()} />
      </View>
    </KeyboardAvoidingView>
  );
}

function Bubble({ m }: { m: Shown }) {
  const t = useTheme();
  const mine = m.role === "user";
  return (
    <View
      accessibilityLabel={`${mine ? "You" : "JARVIS"}: ${m.content}`}
      style={[s.bubble, mine ? { alignSelf: "flex-end", backgroundColor: t.accent } : { alignSelf: "flex-start", backgroundColor: t.panel, borderColor: t.border, borderWidth: 1 }]}
    >
      <Text style={{ color: mine ? t.accentInk : t.ink, fontSize: 15, lineHeight: 21 }}>
        {m.content || (m.status === "streaming" ? "…" : "")}
      </Text>
      {m.error ? <Text style={{ color: t.danger, marginTop: 4 }}>{m.error}</Text> : null}
    </View>
  );
}

const s = StyleSheet.create({
  head: { padding: 16, paddingBottom: 8, flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 12 },
  threadTitle: { flex: 1, fontSize: 16, fontWeight: "600", textAlign: "right" },
  listPad: { padding: 16, gap: 10 },
  bubble: { maxWidth: "85%", borderRadius: 14, padding: 10 },
  composer: { flexDirection: "row", alignItems: "flex-end", gap: 8, padding: 10, borderTopWidth: 1 },
  input: { flex: 1, minHeight: 44, maxHeight: 120, borderWidth: 1, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10, fontSize: 16 },
  tool: { paddingHorizontal: 16 },
  errorPad: { paddingHorizontal: 16, paddingBottom: 6 },
});
