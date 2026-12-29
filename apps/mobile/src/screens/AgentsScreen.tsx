import { useState } from "react";
import { Alert, FlatList, Pressable, RefreshControl, StyleSheet, Text, View } from "react-native";
import type { Approval } from "../api/types";
import { LEVEL_LABELS, isActiveRun, relativeTime, runStatusLabel } from "../lib/format";
import { useApi } from "../state/session";
import { Badge, Body, Button, Card, ErrorBox, Field, Loading, Segmented, Title } from "../ui/kit";
import { useTheme } from "../ui/theme";
import { useLoad } from "../ui/useLoad";
import type { Go } from "./types";

type Tab = "runs" | "approvals" | "projects";

/** Agent execution status, approvals and project monitoring. Approving here is the same owner decision as on the desktop. */
export function AgentsScreen({ projectId, projectName, go }: { projectId?: string; projectName?: string; go: Go }) {
  const t = useTheme();
  const [tab, setTab] = useState<Tab>(projectId ? "runs" : "runs");
  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <View style={s.head}>
        <Title>{projectName ? projectName : "Agents"}</Title>
        {projectId ? (
          <Pressable accessibilityRole="button" onPress={() => go({ name: "agents" })} hitSlop={10}>
            <Text style={{ color: t.accent }}>Show all runs</Text>
          </Pressable>
        ) : null}
        <Segmented
          options={[
            { value: "runs", label: "Runs" },
            { value: "approvals", label: "Approvals" },
            { value: "projects", label: "Projects" },
          ]}
          value={tab}
          onChange={setTab}
        />
      </View>
      {tab === "runs" && <Runs projectId={projectId} />}
      {tab === "approvals" && <Approvals />}
      {tab === "projects" && <Projects go={go} />}
    </View>
  );
}

function Runs({ projectId }: { projectId?: string }) {
  const t = useTheme();
  const api = useApi();
  const list = useLoad(() => api.agents.runs(projectId), [projectId]);
  if (list.status === "loading") return <Loading />;
  if (list.status === "error") return <ErrorBox message={list.error.message} />;
  return (
    <FlatList
      data={list.data.items}
      keyExtractor={(r) => r.id}
      contentContainerStyle={s.pad}
      refreshControl={<RefreshControl refreshing={list.refreshing} onRefresh={() => void list.reload()} />}
      ListEmptyComponent={<Body muted>No agent runs yet. Start one from the desktop or ask in Chat.</Body>}
      renderItem={({ item }) => (
        <Card>
          <View style={s.meta}>
            <Badge
              label={runStatusLabel(item.status)}
              tone={item.status === "failed" ? "danger" : item.status === "completed" ? "success" : isActiveRun(item.status) ? "accent" : "neutral"}
            />
            <Body muted>{relativeTime(item.created_at)}</Body>
          </View>
          <Text style={{ color: t.ink, fontWeight: "600" }}>{item.goal}</Text>
          {item.agents.length ? <Body muted>{item.agents.join(", ")}</Body> : null}
          {item.error ? <Text style={{ color: t.danger }}>{item.error}</Text> : null}
          {item.result ? (
            <Body numberOfLines={4}>{item.result}</Body>
          ) : null}
        </Card>
      )}
      ItemSeparatorComponent={() => <View style={{ height: 10 }} />}
    />
  );
}

function Approvals() {
  const api = useApi();
  const list = useLoad(() => api.agents.approvals());
  const [codes, setCodes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const decide = (a: Approval, approve: boolean) => {
    const verb = approve ? "Approve" : "Reject";
    Alert.alert(`${verb} this?`, `${a.summary}\n\n${LEVEL_LABELS[a.level] ?? `Level ${a.level}`} · ${a.agent} · ${a.tool}`, [
      { text: "Cancel", style: "cancel" },
      {
        text: verb,
        style: approve ? "default" : "destructive",
        onPress: () => {
          void (async () => {
            setBusy(a.id);
            setError(null);
            try {
              if (approve) await api.agents.approve(a.id, a.needs_code ? codes[a.id] : undefined);
              else await api.agents.reject(a.id);
              await list.reload();
            } catch (e) {
              setError(e instanceof Error ? e.message : "That did not go through.");
            } finally {
              setBusy(null);
            }
          })();
        },
      },
    ]);
  };

  if (list.status === "loading") return <Loading />;
  if (list.status === "error") return <ErrorBox message={list.error.message} />;
  return (
    <FlatList
      data={list.data.items}
      keyExtractor={(a) => a.id}
      contentContainerStyle={s.pad}
      refreshControl={<RefreshControl refreshing={list.refreshing} onRefresh={() => void list.reload()} />}
      ListHeaderComponent={error ? <ErrorBox message={error} /> : undefined}
      ListEmptyComponent={<Body muted>Nothing is waiting for you.</Body>}
      renderItem={({ item }) => (
        <Card>
          <View style={s.meta}>
            <Badge label={LEVEL_LABELS[item.level] ?? `Level ${item.level}`} tone={item.level >= 3 ? "warning" : "neutral"} />
            <Body muted>expires {relativeTime(item.expires_at)}</Body>
          </View>
          <Body>{item.summary}</Body>
          <Body muted>{`${item.agent} · ${item.tool}`}</Body>
          {item.needs_code && item.confirm_code ? (
            <Field
              label={`Type ${item.confirm_code} to confirm`}
              value={codes[item.id] ?? ""}
              onChangeText={(v) => setCodes((c) => ({ ...c, [item.id]: v }))}
              autoCapitalize="characters"
              autoCorrect={false}
            />
          ) : null}
          <View style={s.actions}>
            <View style={{ flex: 1 }}>
              <Button label="Reject" kind="ghost" onPress={() => decide(item, false)} disabled={busy === item.id} />
            </View>
            <View style={{ flex: 1 }}>
              <Button
                label="Approve"
                onPress={() => decide(item, true)}
                busy={busy === item.id}
                disabled={item.needs_code && (codes[item.id] ?? "").trim().toUpperCase() !== (item.confirm_code ?? "").toUpperCase()}
              />
            </View>
          </View>
        </Card>
      )}
      ItemSeparatorComponent={() => <View style={{ height: 10 }} />}
    />
  );
}

function Projects({ go }: { go: Go }) {
  const t = useTheme();
  const api = useApi();
  const list = useLoad(() => api.projects.list());
  if (list.status === "loading") return <Loading />;
  if (list.status === "error") return <ErrorBox message={list.error.message} />;
  return (
    <FlatList
      data={list.data}
      keyExtractor={(p) => p.id}
      contentContainerStyle={s.pad}
      refreshControl={<RefreshControl refreshing={list.refreshing} onRefresh={() => void list.reload()} />}
      ListEmptyComponent={<Body muted>No workspace projects yet.</Body>}
      renderItem={({ item }) => (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Runs for ${item.name}`}
          onPress={() => go({ name: "agents", projectId: item.id, projectName: item.name })}
        >
          <Card>
            <Text style={{ color: t.ink, fontWeight: "600" }}>{item.name}</Text>
            {item.description ? <Body muted>{item.description}</Body> : null}
            <Body muted>Updated {relativeTime(item.updated_at)}</Body>
          </Card>
        </Pressable>
      )}
      ItemSeparatorComponent={() => <View style={{ height: 10 }} />}
    />
  );
}

const s = StyleSheet.create({
  head: { padding: 16, paddingBottom: 8, gap: 10 },
  pad: { padding: 16 },
  meta: { flexDirection: "row", gap: 8, alignItems: "center", flexWrap: "wrap" },
  actions: { flexDirection: "row", gap: 10, marginTop: 6 },
});
