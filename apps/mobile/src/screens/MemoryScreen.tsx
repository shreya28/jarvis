import { useState } from "react";
import { FlatList, RefreshControl, StyleSheet, Text, View } from "react-native";
import { useApi } from "../state/session";
import { Badge, Body, Button, Card, ErrorBox, Field, Loading, Title } from "../ui/kit";
import { useTheme } from "../ui/theme";
import { useLoad } from "../ui/useLoad";

/** The same memory store the desktop uses: what you save here is there at once, and the other way round. */
export function MemoryScreen() {
  const t = useTheme();
  const api = useApi();
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const list = useLoad(() => api.memory.list(search || undefined), [search]);
  const [adding, setAdding] = useState(false);
  const [subject, setSubject] = useState("");
  const [content, setContent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.memory.create({ subject: subject.trim(), content: content.trim(), kind: "fact" });
      setSubject("");
      setContent("");
      setAdding(false);
      await list.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save it.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <FlatList
      style={{ backgroundColor: t.bg }}
      contentContainerStyle={s.wrap}
      data={list.status === "ready" ? list.data.items : []}
      keyExtractor={(m) => m.id}
      refreshControl={<RefreshControl refreshing={list.refreshing} onRefresh={() => void list.reload()} />}
      ListHeaderComponent={
        <View style={{ gap: 12 }}>
          <Title>Memory</Title>
          <Field
            label="Search memories"
            value={query}
            onChangeText={setQuery}
            onSubmitEditing={() => setSearch(query.trim())}
            returnKeyType="search"
            placeholder="People, projects, preferences…"
          />
          <Button label={adding ? "Cancel" : "Remember something"} kind="ghost" onPress={() => setAdding((a) => !a)} />
          {adding ? (
            <Card>
              <Field label="About" value={subject} onChangeText={setSubject} maxLength={120} placeholder="e.g. Viva date" />
              <Field label="What to remember" value={content} onChangeText={setContent} multiline maxLength={2000} />
              <Button label="Save memory" onPress={() => void save()} busy={busy} disabled={!subject.trim() || !content.trim()} />
            </Card>
          ) : null}
          {error ? <ErrorBox message={error} /> : null}
          {list.status === "loading" && <Loading />}
          {list.status === "error" && <ErrorBox message={list.error.message} />}
          {list.status === "ready" ? <Body muted>{`${list.data.total} memories${search ? ` match “${search}”` : ""}`}</Body> : null}
        </View>
      }
      renderItem={({ item }) => (
        <Card>
          <View style={s.meta}>
            <Badge label={item.kind} />
            {item.pinned ? <Badge label="Pinned" tone="accent" /> : null}
          </View>
          <Text style={{ color: t.ink, fontWeight: "600" }}>{item.subject}</Text>
          <Body>{item.content}</Body>
        </Card>
      )}
      ItemSeparatorComponent={() => <View style={{ height: 10 }} />}
    />
  );
}

const s = StyleSheet.create({ wrap: { padding: 16, gap: 12 }, meta: { flexDirection: "row", gap: 6 } });
