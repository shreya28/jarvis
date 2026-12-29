import * as LocalAuthentication from "expo-local-authentication";
import { useState } from "react";
import { Alert, ScrollView, StyleSheet, Switch, Text, View } from "react-native";
import { setBackgroundChecks } from "../lib/background";
import { notificationsAllowed } from "../lib/notify";
import { useSession } from "../state/session";
import { Body, Button, Card, ErrorBox, Title } from "../ui/kit";
import { useTheme } from "../ui/theme";

export const APP_VERSION = "0.17.0";

export function SettingsScreen() {
  const t = useTheme();
  const { server, user, prefs, updatePrefs, unpair } = useSession();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const toggleBackground = async (on: boolean) => {
    setError(null);
    try {
      if (on && !(await notificationsAllowed(true))) {
        setError("Notifications are turned off for JARVIS in the phone's settings.");
        return;
      }
      await setBackgroundChecks(on);
      await updatePrefs({ backgroundChecks: on });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not change background checks.");
    }
  };

  const toggleLock = async (on: boolean) => {
    setError(null);
    if (on) {
      if (!(await LocalAuthentication.hasHardwareAsync()) || !(await LocalAuthentication.isEnrolledAsync())) {
        setError("Set up a fingerprint, face or screen lock on the phone first.");
        return;
      }
      const ok = await LocalAuthentication.authenticateAsync({ promptMessage: "Confirm to turn on the lock" });
      if (!ok.success) return;
    }
    await updatePrefs({ biometricLock: on });
  };

  const confirmUnpair = () =>
    Alert.alert("Unpair this phone?", "The app signs out and forgets the address. You can pair again with a new code.", [
      { text: "Cancel", style: "cancel" },
      {
        text: "Unpair",
        style: "destructive",
        onPress: () => {
          setBusy(true);
          void unpair().finally(() => setBusy(false));
        },
      },
    ]);

  return (
    <ScrollView style={{ backgroundColor: t.bg }} contentContainerStyle={s.wrap}>
      <Title>Settings</Title>
      <Card>
        <Body muted>Connected to</Body>
        <Text style={{ color: t.ink }}>{server}</Text>
        {user ? <Body muted>{`Signed in as ${user.display_name}`}</Body> : null}
      </Card>
      {error ? <ErrorBox message={error} /> : null}
      <Toggle
        label="Read replies aloud"
        hint="After you ask by voice, JARVIS speaks its answer."
        value={prefs.speakReplies}
        onChange={(v) => void updatePrefs({ speakReplies: v })}
      />
      <Toggle
        label="Background checks"
        hint="Checks for new notifications while the app is closed. The phone decides how often (15 minutes at the earliest). Needs JARVIS to be reachable."
        value={prefs.backgroundChecks}
        onChange={(v) => void toggleBackground(v)}
      />
      <Toggle
        label="Fingerprint or face lock"
        hint="Ask before opening JARVIS, and again after a minute away."
        value={prefs.biometricLock}
        onChange={(v) => void toggleLock(v)}
      />
      <Card>
        <Body muted>
          Remote push notifications (Firebase or Apple) are not set up: they need your own Firebase and Apple developer
          accounts. The app checks for notifications itself instead.
        </Body>
      </Card>
      <Button label="Unpair this phone" kind="danger" onPress={confirmUnpair} busy={busy} />
      <Body muted>{`JARVIS companion ${APP_VERSION}`}</Body>
    </ScrollView>
  );
}

function Toggle({ label, hint, value, onChange }: { label: string; hint: string; value: boolean; onChange: (v: boolean) => void }) {
  const t = useTheme();
  return (
    <Card>
      <View style={s.toggle}>
        <Text style={{ color: t.ink, fontWeight: "600", flex: 1 }}>{label}</Text>
        <Switch accessibilityLabel={label} value={value} onValueChange={onChange} />
      </View>
      <Body muted>{hint}</Body>
    </Card>
  );
}

const s = StyleSheet.create({ wrap: { padding: 16, gap: 12 }, toggle: { flexDirection: "row", alignItems: "center", gap: 10 } });
