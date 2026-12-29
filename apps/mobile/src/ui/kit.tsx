import type { ReactNode } from "react";
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
  type TextInputProps,
  type ViewStyle,
} from "react-native";
import { useTheme } from "./theme";

export function Title({ children }: { children: ReactNode }) {
  const t = useTheme();
  return (
    <Text accessibilityRole="header" style={[s.title, { color: t.ink }]}>
      {children}
    </Text>
  );
}

export function Body({ children, muted, style, numberOfLines }: { children: ReactNode; muted?: boolean; style?: object; numberOfLines?: number }) {
  const t = useTheme();
  return (
    <Text numberOfLines={numberOfLines} style={[s.body, { color: muted ? t.muted : t.ink2 }, style]}>
      {children}
    </Text>
  );
}

export function Card({ children, style }: { children: ReactNode; style?: ViewStyle }) {
  const t = useTheme();
  return <View style={[s.card, { backgroundColor: t.panel, borderColor: t.border }, style]}>{children}</View>;
}

export function Button({
  label,
  onPress,
  kind = "primary",
  disabled,
  busy,
  accessibilityLabel,
}: {
  label: string;
  onPress: () => void;
  kind?: "primary" | "ghost" | "danger";
  disabled?: boolean;
  busy?: boolean;
  accessibilityLabel?: string;
}) {
  const t = useTheme();
  const bg = kind === "primary" ? t.accent : kind === "danger" ? t.danger : "transparent";
  const fg = kind === "primary" ? t.accentInk : kind === "danger" ? "#ffffff" : t.accent;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ disabled: !!disabled || !!busy, busy: !!busy }}
      disabled={disabled || busy}
      onPress={onPress}
      style={({ pressed }) => [
        s.button,
        { backgroundColor: bg, borderColor: kind === "ghost" ? t.border : bg, opacity: disabled ? 0.5 : pressed ? 0.8 : 1 },
      ]}
    >
      {busy ? <ActivityIndicator color={fg} /> : <Text style={[s.buttonText, { color: fg }]}>{label}</Text>}
    </Pressable>
  );
}

export function Field({ label, hint, ...props }: TextInputProps & { label: string; hint?: string }) {
  const t = useTheme();
  return (
    <View style={s.field}>
      <Text style={[s.label, { color: t.ink2 }]}>{label}</Text>
      <TextInput
        accessibilityLabel={label}
        placeholderTextColor={t.muted}
        style={[s.input, { color: t.ink, borderColor: t.border, backgroundColor: t.bg }]}
        {...props}
      />
      {hint ? <Text style={[s.hint, { color: t.muted }]}>{hint}</Text> : null}
    </View>
  );
}

export function ErrorBox({ message }: { message: string }) {
  const t = useTheme();
  return (
    <View accessible accessibilityRole="alert" accessibilityLiveRegion="assertive" style={[s.error, { borderColor: t.danger }]}>
      <Text style={{ color: t.danger }}>{message}</Text>
    </View>
  );
}

export function Badge({ label, tone = "neutral" }: { label: string; tone?: "neutral" | "accent" | "warning" | "danger" | "success" }) {
  const t = useTheme();
  const color = tone === "accent" ? t.accent : tone === "warning" ? t.warning : tone === "danger" ? t.danger : tone === "success" ? t.success : t.muted;
  return (
    <View style={[s.badge, { borderColor: color }]}>
      <Text style={[s.badgeText, { color }]}>{label}</Text>
    </View>
  );
}

export function Loading() {
  const t = useTheme();
  return (
    <View style={s.center} accessibilityLabel="Loading">
      <ActivityIndicator color={t.accent} />
    </View>
  );
}

export function Segmented<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { value: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  const t = useTheme();
  return (
    <View accessibilityRole="tablist" style={[s.segmented, { borderColor: t.border }]}>
      {options.map((o) => {
        const on = o.value === value;
        return (
          <Pressable
            key={o.value}
            accessibilityRole="tab"
            accessibilityState={{ selected: on }}
            onPress={() => onChange(o.value)}
            style={[s.segment, on && { backgroundColor: t.accent }]}
          >
            <Text style={{ color: on ? t.accentInk : t.ink2, fontWeight: on ? "600" : "400" }}>{o.label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const s = StyleSheet.create({
  title: { fontSize: 22, fontWeight: "700", marginBottom: 8 },
  body: { fontSize: 15, lineHeight: 21 },
  card: { borderWidth: 1, borderRadius: 12, padding: 14, gap: 6 },
  button: { minHeight: 44, borderRadius: 10, borderWidth: 1, paddingHorizontal: 16, alignItems: "center", justifyContent: "center" },
  buttonText: { fontSize: 15, fontWeight: "600" },
  field: { gap: 6 },
  label: { fontSize: 14, fontWeight: "500" },
  input: { minHeight: 44, borderWidth: 1, borderRadius: 10, paddingHorizontal: 12, fontSize: 16 },
  hint: { fontSize: 12 },
  error: { borderWidth: 1, borderRadius: 10, padding: 10 },
  badge: { borderWidth: 1, borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2, alignSelf: "flex-start" },
  badgeText: { fontSize: 12, fontWeight: "600" },
  center: { padding: 24, alignItems: "center" },
  segmented: { flexDirection: "row", borderWidth: 1, borderRadius: 10, overflow: "hidden" },
  segment: { flex: 1, minHeight: 40, alignItems: "center", justifyContent: "center" },
});
