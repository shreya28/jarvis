import { useState } from "react";
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet } from "react-native";
import { ApiError, OfflineError } from "../api/client";
import { useSession } from "../state/session";
import { Body, Button, Card, ErrorBox, Field, Title } from "../ui/kit";
import { useTheme } from "../ui/theme";

export function PairScreen() {
  const t = useTheme();
  const { pair, defaultDeviceName } = useSession();
  const [server, setServer] = useState("http://127.0.0.1:8040");
  const [code, setCode] = useState("");
  const [name, setName] = useState(defaultDeviceName);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await pair(server, code, name);
    } catch (e) {
      if (e instanceof ApiError || e instanceof OfflineError || e instanceof Error) setError(e.message);
      else setError("Pairing failed. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: t.bg }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <ScrollView contentContainerStyle={s.wrap} keyboardShouldPersistTaps="handled">
        <Title>Pair with JARVIS</Title>
        <Body>
          On your computer, open JARVIS → Settings → Phones and press “Pair a phone”. Type the code it shows here.
        </Body>
        <Card>
          <Body muted>
            Over USB, run “adb reverse tcp:8040 tcp:8040” on the computer and keep the address below. Over Wi-Fi,
            use the HTTPS address you set up for JARVIS.
          </Body>
        </Card>
        <Field
          label="JARVIS address"
          value={server}
          onChangeText={setServer}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="url"
          inputMode="url"
        />
        <Field
          label="Pairing code"
          value={code}
          onChangeText={setCode}
          autoCapitalize="characters"
          autoCorrect={false}
          placeholder="ABCDE-FGHJK"
          hint="Works once and expires after 10 minutes."
        />
        <Field label="Name for this phone" value={name} onChangeText={setName} maxLength={60} hint="Shown in Settings → Phones." />
        {error ? <ErrorBox message={error} /> : null}
        <Button label="Pair" onPress={() => void submit()} busy={busy} disabled={!code.trim() || !name.trim()} />
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const s = StyleSheet.create({ wrap: { padding: 20, gap: 16, paddingTop: 48 } });
