import { useState } from "react";
import { FlatList, Pressable, RefreshControl, StyleSheet, Text, View } from "react-native";
import type { Task, TaskStatus } from "../api/types";
import { checkDueDate } from "../lib/format";
import { useApi } from "../state/session";
import { Badge, Body, Button, Card, ErrorBox, Field, Loading, Segmented, Title } from "../ui/kit";
import { useTheme } from "../ui/theme";
import { useLoad } from "../ui/useLoad";

const NEXT: Record<TaskStatus, TaskStatus> = { open: "doing", doing: "done", done: "open" };
const STATUS_LABEL: Record<TaskStatus, string> = { open: "To do", doing: "Doing", done: "Done" };

export function TasksScreen() {
  const t = useTheme();
  const api = useApi();
  const [filter, setFilter] = useState<TaskStatus | "active">("active");
  const list = useLoad(() => api.tasks.list(filter === "active" ? undefined : filter), [filter]);
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const [priority, setPriority] = useState<Task["priority"]>("normal");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const add = async () => {
    const d = checkDueDate(due);
    if (!d.ok) {
      setError(d.reason);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.tasks.create({ title: title.trim(), priority, due_on: d.value });
      setTitle("");
      setDue("");
      await list.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not add the task.");
    } finally {
      setBusy(false);
    }
  };

  const move = async (task: Task) => {
    setError(null);
    try {
      await api.tasks.setStatus(task.id, NEXT[task.status]);
      await list.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not update the task.");
    }
  };

  const shown = list.status === "ready" ? list.data.filter((x) => (filter === "active" ? x.status !== "done" : true)) : [];

  return (
    <FlatList
      style={{ backgroundColor: t.bg }}
      contentContainerStyle={s.wrap}
      data={shown}
      keyExtractor={(x) => x.id}
      refreshControl={<RefreshControl refreshing={list.refreshing} onRefresh={() => void list.reload()} />}
      ListHeaderComponent={
        <View style={{ gap: 12 }}>
          <Title>Tasks</Title>
          <Field label="New task" value={title} onChangeText={setTitle} maxLength={300} placeholder="What needs doing?" />
          <Field label="Due (optional)" value={due} onChangeText={setDue} placeholder="YYYY-MM-DD" autoCapitalize="none" />
          <Segmented
            options={[
              { value: "low", label: "Low" },
              { value: "normal", label: "Normal" },
              { value: "high", label: "High" },
            ]}
            value={priority}
            onChange={setPriority}
          />
          <Button label="Add task" onPress={() => void add()} busy={busy} disabled={!title.trim()} />
          {error ? <ErrorBox message={error} /> : null}
          <Segmented
            options={[
              { value: "active", label: "Active" },
              { value: "done", label: "Done" },
            ]}
            value={filter === "done" ? "done" : "active"}
            onChange={(v) => setFilter(v)}
          />
          {list.status === "loading" && <Loading />}
          {list.status === "error" && <ErrorBox message={list.error.message} />}
        </View>
      }
      ListEmptyComponent={list.status === "ready" ? <Body muted>Nothing here.</Body> : undefined}
      renderItem={({ item }) => (
        <Card>
          <Text style={{ color: t.ink, fontWeight: "600", textDecorationLine: item.status === "done" ? "line-through" : "none" }}>
            {item.title}
          </Text>
          <View style={s.meta}>
            <Badge label={STATUS_LABEL[item.status]} tone={item.status === "doing" ? "accent" : item.status === "done" ? "success" : "neutral"} />
            {item.priority === "high" ? <Badge label="High" tone="warning" /> : null}
            {item.due_on ? <Badge label={`${item.overdue ? "Overdue · " : "Due "}${item.due_on}`} tone={item.overdue ? "danger" : "neutral"} /> : null}
          </View>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`Mark "${item.title}" as ${STATUS_LABEL[NEXT[item.status]]}`}
            onPress={() => void move(item)}
            hitSlop={8}
          >
            <Text style={{ color: t.accent, fontWeight: "600" }}>Move to {STATUS_LABEL[NEXT[item.status]]}</Text>
          </Pressable>
        </Card>
      )}
      ItemSeparatorComponent={() => <View style={{ height: 10 }} />}
    />
  );
}

const s = StyleSheet.create({ wrap: { padding: 16, gap: 12 }, meta: { flexDirection: "row", gap: 6, flexWrap: "wrap" } });
