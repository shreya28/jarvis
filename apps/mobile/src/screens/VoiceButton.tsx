import { RecordingPresets, requestRecordingPermissionsAsync, useAudioRecorder } from "expo-audio";
import { useRef, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { prepareToRecord, recordingBytes } from "../lib/voice";
import { useApi } from "../state/session";
import { useTheme } from "../ui/theme";

const MIN_RECORDING_MS = 600;

/**
 * Tap to start, tap again to stop. The microphone is on only between the two taps, and a red "Listening"
 * label shows the whole time. The recording is sent to JARVIS on your computer to be transcribed, then deleted.
 */
export function VoiceButton({ onText, onError, disabled }: { onText: (text: string) => void; onError: (m: string) => void; disabled?: boolean }) {
  const t = useTheme();
  const api = useApi();
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const [state, setState] = useState<"idle" | "listening" | "working">("idle");
  const startedAt = useRef(0);

  const start = async () => {
    const perm = await requestRecordingPermissionsAsync();
    if (!perm.granted) {
      onError("JARVIS needs the microphone for voice. Allow it in the phone's settings.");
      return;
    }
    await prepareToRecord();
    await recorder.prepareToRecordAsync();
    recorder.record();
    startedAt.current = Date.now();
    setState("listening");
  };

  const stop = async () => {
    setState("working");
    try {
      await recorder.stop();
      const uri = recorder.uri;
      const bytes = uri ? await recordingBytes(uri) : new Uint8Array();
      if (Date.now() - startedAt.current < MIN_RECORDING_MS || bytes.length < 100) {
        onError("That was too short to hear. Tap, speak, then tap again.");
        return;
      }
      const result = await api.voice.transcribe(bytes, "audio/mp4");
      if (!result.text.trim()) onError("I didn't catch anything. Try again a little closer to the phone.");
      else onText(result.text.trim());
    } catch (e) {
      onError(e instanceof Error ? e.message : "Voice failed. Try again.");
    } finally {
      setState("idle");
    }
  };

  const listening = state === "listening";
  return (
    <View style={s.wrap}>
      {listening ? (
        <Text accessibilityLiveRegion="polite" style={[s.live, { color: t.danger }]}>
          ● Listening
        </Text>
      ) : null}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={listening ? "Stop listening and send" : "Speak to JARVIS"}
        accessibilityState={{ disabled: disabled || state === "working", busy: state === "working" }}
        disabled={disabled || state === "working"}
        onPress={() => void (listening ? stop() : start())}
        style={[s.button, { borderColor: listening ? t.danger : t.border, backgroundColor: listening ? t.danger : t.panel }]}
      >
        <Text style={{ color: listening ? "#fff" : t.ink, fontSize: 18 }}>{state === "working" ? "…" : listening ? "■" : "🎤"}</Text>
      </Pressable>
    </View>
  );
}

const s = StyleSheet.create({
  wrap: { alignItems: "center" },
  live: { fontSize: 11, fontWeight: "700" },
  button: { width: 44, height: 44, borderRadius: 22, borderWidth: 1, alignItems: "center", justifyContent: "center" },
});
