import * as Notifications from "expo-notifications";
import { StatusBar } from "expo-status-bar";
import { useCallback, useEffect, useState } from "react";
import {
  AppState,
  BackHandler,
  Platform,
  Pressable,
  SafeAreaView,
  StatusBar as RNStatusBar,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { checkForNotifications } from "./src/lib/checks";
import { ChatScreen } from "./src/screens/ChatScreen";
import { AgentsScreen } from "./src/screens/AgentsScreen";
import { HomeScreen } from "./src/screens/HomeScreen";
import { LockScreen } from "./src/screens/LockScreen";
import { MemoryScreen } from "./src/screens/MemoryScreen";
import { NotificationsScreen } from "./src/screens/NotificationsScreen";
import { PairScreen } from "./src/screens/PairScreen";
import { SettingsScreen } from "./src/screens/SettingsScreen";
import { TasksScreen } from "./src/screens/TasksScreen";
import type { Route } from "./src/screens/types";
import { SessionProvider, useSession } from "./src/state/session";
import { Loading } from "./src/ui/kit";
import { useTheme } from "./src/ui/theme";

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: false,
    shouldSetBadge: false,
  }),
});

const TABS: { name: Route["name"]; label: string }[] = [
  { name: "home", label: "Home" },
  { name: "chat", label: "Chat" },
  { name: "tasks", label: "Tasks" },
  { name: "memory", label: "Memory" },
  { name: "agents", label: "Agents" },
];
const POLL_MS = 30_000;
const ANDROID_TOP = Platform.OS === "android" ? (RNStatusBar.currentHeight ?? 0) : 0;

export default function App() {
  return (
    <SessionProvider>
      <Root />
    </SessionProvider>
  );
}

function Root() {
  const t = useTheme();
  const { status } = useSession();
  return (
    // SafeAreaView only pads on iOS; Android draws edge to edge, so pad by the status bar there.
    <SafeAreaView style={{ flex: 1, backgroundColor: t.bg, paddingTop: ANDROID_TOP }}>
      <StatusBar style="auto" />
      {status === "loading" && <Loading />}
      {status === "unpaired" && <PairScreen />}
      {status === "locked" && <LockScreen />}
      {status === "ready" && <Main />}
    </SafeAreaView>
  );
}

function Main() {
  const t = useTheme();
  const { api } = useSession();
  const [route, setRoute] = useState<Route>({ name: "home" });
  const [unread, setUnread] = useState(0);

  const refreshUnread = useCallback(async () => {
    if (!api) return;
    try {
      setUnread((await api.notifications.list(1)).unread);
      await checkForNotifications();
    } catch {
      // Offline: try again on the next tick.
    }
  }, [api]);

  // While the app is open, look for new notifications every 30 seconds and when it comes back to the front.
  useEffect(() => {
    void refreshUnread();
    const id = setInterval(() => {
      if (AppState.currentState === "active") void refreshUnread();
    }, POLL_MS);
    const sub = AppState.addEventListener("change", (s) => s === "active" && void refreshUnread());
    return () => {
      clearInterval(id);
      sub.remove();
    };
  }, [refreshUnread]);

  // Android back: thread → chat list → home.
  useEffect(() => {
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      if (route.name === "chat" && route.conversationId !== undefined) {
        setRoute({ name: "chat" });
        return true;
      }
      if (route.name === "agents" && route.projectId) {
        setRoute({ name: "agents" });
        return true;
      }
      if (route.name !== "home") {
        setRoute({ name: "home" });
        return true;
      }
      return false;
    });
    return () => sub.remove();
  }, [route]);

  return (
    <View style={{ flex: 1 }}>
      <View style={[styles.top, { borderColor: t.border }]}>
        <Text style={[styles.brand, { color: t.ink }]}>JARVIS</Text>
        <View style={styles.topActions}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={unread ? `Notifications, ${unread} unread` : "Notifications"}
            onPress={() => setRoute({ name: "notifications" })}
            hitSlop={10}
          >
            <Text style={{ color: unread ? t.accent : t.ink2, fontSize: 15 }}>{unread ? `Inbox (${unread})` : "Inbox"}</Text>
          </Pressable>
          <Pressable accessibilityRole="button" accessibilityLabel="Settings" onPress={() => setRoute({ name: "settings" })} hitSlop={10}>
            <Text style={{ color: t.ink2, fontSize: 15 }}>Settings</Text>
          </Pressable>
        </View>
      </View>
      <View style={{ flex: 1 }}>
        {route.name === "home" && <HomeScreen go={setRoute} />}
        {route.name === "chat" && <ChatScreen conversationId={route.conversationId} go={setRoute} />}
        {route.name === "tasks" && <TasksScreen />}
        {route.name === "memory" && <MemoryScreen />}
        {route.name === "agents" && (
          <AgentsScreen key={route.projectId ?? "all"} projectId={route.projectId} projectName={route.projectName} go={setRoute} />
        )}
        {route.name === "notifications" && <NotificationsScreen onChanged={() => void refreshUnread()} />}
        {route.name === "settings" && <SettingsScreen />}
      </View>
      <View accessibilityRole="tablist" style={[styles.tabs, { borderColor: t.border, backgroundColor: t.panel }]}>
        {TABS.map((tab) => {
          const on = route.name === tab.name;
          return (
            <Pressable
              key={tab.name}
              accessibilityRole="tab"
              accessibilityState={{ selected: on }}
              onPress={() => setRoute({ name: tab.name } as Route)}
              style={styles.tab}
            >
              <Text style={{ color: on ? t.accent : t.muted, fontWeight: on ? "700" : "500" }}>{tab.label}</Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  top: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingHorizontal: 16, paddingVertical: 10, borderBottomWidth: 1 },
  brand: { fontSize: 18, fontWeight: "800", letterSpacing: 2 },
  topActions: { flexDirection: "row", gap: 18 },
  tabs: { flexDirection: "row", borderTopWidth: 1 },
  tab: { flex: 1, minHeight: 52, alignItems: "center", justifyContent: "center" },
});
