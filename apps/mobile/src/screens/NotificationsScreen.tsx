import { FlatList, Pressable, RefreshControl, StyleSheet, Text, View } from "react-native";
import { relativeTime } from "../lib/format";
import { useApi } from "../state/session";
import { Badge, Body, Button, Card, ErrorBox, Loading, Title } from "../ui/kit";
import { useTheme } from "../ui/theme";
import { useLoad } from "../ui/useLoad";

export function NotificationsScreen({ onChanged }: { onChanged: () => void }) {
  const t = useTheme();
  const api = useApi();
  const list = useLoad(() => api.notifications.list(50));

  const readAll = async () => {
    await api.notifications.readAll();
    await list.reload();
    onChanged();
  };
  const read = async (id: string) => {
    await api.notifications.read(id);
    await list.reload();
    onChanged();
  };

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <View style={s.head}>
        <Title>Notifications</Title>
        {list.status === "ready" && list.data.unread > 0 ? (
          <Button label="Mark all read" kind="ghost" onPress={() => void readAll()} />
        ) : null}
      </View>
      {list.status === "loading" && <Loading />}
      {list.status === "error" && <ErrorBox message={list.error.message} />}
      {list.status === "ready" && (
        <FlatList
          data={list.data.items}
          keyExtractor={(n) => n.id}
          contentContainerStyle={s.pad}
          refreshControl={<RefreshControl refreshing={list.refreshing} onRefresh={() => void list.reload()} />}
          ListEmptyComponent={<Body muted>Nothing new.</Body>}
          renderItem={({ item }) => (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`${item.read_at ? "" : "Unread: "}${item.title}`}
              accessibilityHint={item.read_at ? undefined : "Marks it as read"}
              onPress={() => (item.read_at ? undefined : void read(item.id))}
            >
              <Card style={item.read_at ? undefined : { borderColor: t.accent }}>
                <View style={s.meta}>
                  {!item.read_at ? <Badge label="New" tone="accent" /> : null}
                  {item.level === "warning" || item.level === "error" ? <Badge label={item.level} tone="warning" /> : null}
                  <Body muted>{`${item.source} · ${relativeTime(item.created_at)}`}</Body>
                </View>
                <Text style={{ color: t.ink, fontWeight: "600" }}>{item.title}</Text>
                {item.body ? <Body>{item.body}</Body> : null}
              </Card>
            </Pressable>
          )}
          ItemSeparatorComponent={() => <View style={{ height: 10 }} />}
        />
      )}
    </View>
  );
}

const s = StyleSheet.create({
  head: { padding: 16, paddingBottom: 8, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  pad: { padding: 16 },
  meta: { flexDirection: "row", gap: 6, alignItems: "center", flexWrap: "wrap" },
});
