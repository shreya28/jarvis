import { useEffect, useState } from "react";
import { StyleSheet, View } from "react-native";
import { useSession } from "../state/session";
import { Body, Button, Title } from "../ui/kit";
import { useTheme } from "../ui/theme";

export function LockScreen() {
  const t = useTheme();
  const { unlock } = useSession();
  const [failed, setFailed] = useState(false);
  const attempt = async () => setFailed(!(await unlock()));
  useEffect(() => {
    void attempt();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <View style={[s.wrap, { backgroundColor: t.bg }]}>
      <Title>JARVIS is locked</Title>
      <Body muted>{failed ? "Not unlocked. Try again." : "Use your fingerprint, face or screen lock."}</Body>
      <Button label="Unlock" onPress={() => void attempt()} />
    </View>
  );
}

const s = StyleSheet.create({ wrap: { flex: 1, padding: 24, justifyContent: "center", gap: 16 } });
