import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { OfflineError } from "../api/client";
import { isActiveRun, relativeTime } from "../lib/format";
import { useApi } from "../state/session";
import { Badge, Body, Card, ErrorBox, Loading, Title } from "../ui/kit";
import { useTheme } from "../ui/theme";
import { useLoad } from "../ui/useLoad";
import type { Go } from "./types";

/** Cross-device continuity: what is happening now, from the same server the desktop uses. */
export function HomeScreen({ go }: { go: Go }) {
  const t = useTheme();
  const api = useApi();
  const data = useLoad(async () => {
    const [convos, runs, approvals, tasks, notes] = await Promise.all([
      api.conversations.list(1),
      api.agents.runs(),
      api.agents.approvals(),
      api.tasks.list(),
      api.notifications.list(20),
    ]);
    return { last: convos[0] ?? null, runs: runs.items, approvals: approvals.pending, tasks, unread: notes.unread };
  });

  return (
    <ScrollView
      style={{ backgroundColor: t.bg }}
      contentContainerStyle={s.wrap}
      refreshControl={<RefreshControl refreshing={data.refreshing} onRefresh={() => void data.reload()} />}
    >
      <Title>Today</Title>
      {data.status === "loading" && <Loading />}
      {data.status === "error" && (
        <ErrorBox message={data.error instanceof OfflineError ? data.error.message : `Could not load: ${data.error.message}`} />
      )}
      {data.status === "ready" && (
        <>
          {data.data.last ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`Continue conversation: ${data.data.last.title}`}
              onPress={() => go({ name: "chat", conversationId: data.data.last!.id })}
            >
              <Card>
                <Text style={[s.kicker, { color: t.accent }]}>Continue where you left off</Text>
                <Text style={[s.big, { color: t.ink }]} numberOfLines={2}>
                  {data.data.last.title}
                </Text>
                <Body muted>Last active {relativeTime(data.data.last.updated_at)}</Body>
              </Card>
            </Pressable>
          ) : (
            <Card>
              <Body>No conversations yet. Start one in Chat.</Body>
            </Card>
          )}
          <View style={s.row}>
            <Tile label="Agents running" value={data.data.runs.filter((r) => isActiveRun(r.status)).length} onPress={() => go({ name: "agents" })} />
            <Tile label="Approvals waiting" value={data.data.approvals} tone={data.data.approvals ? "warning" : undefined} onPress={() => go({ name: "agents" })} />
          </View>
          <View style={s.row}>
            <Tile
              label="Tasks overdue"
              value={data.data.tasks.filter((x) => x.overdue).length}
              tone={data.data.tasks.some((x) => x.overdue) ? "danger" : undefined}
              onPress={() => go({ name: "tasks" })}
            />
            <Tile label="Unread" value={data.data.unread} onPress={() => go({ name: "notifications" })} />
          </View>
        </>
      )}
    </ScrollView>
  );
}

function Tile({ label, value, tone, onPress }: { label: string; value: number; tone?: "warning" | "danger"; onPress: () => void }) {
  const t = useTheme();
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`${label}: ${value}`} onPress={onPress} style={{ flex: 1 }}>
      <Card>
        <Text style={[s.num, { color: tone === "danger" ? t.danger : tone === "warning" ? t.warning : t.ink }]}>{value}</Text>
        <Body muted>{label}</Body>
        {tone && value > 0 ? <Badge label="Look" tone={tone} /> : null}
      </Card>
    </Pressable>
  );
}

const s = StyleSheet.create({
  wrap: { padding: 16, gap: 12 },
  row: { flexDirection: "row", gap: 12 },
  kicker: { fontSize: 13, fontWeight: "600" },
  big: { fontSize: 18, fontWeight: "600" },
  num: { fontSize: 28, fontWeight: "700" },
});
