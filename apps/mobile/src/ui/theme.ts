import { useColorScheme } from "react-native";

// Dark by default, as on the desktop; follows the phone's light theme when it is set.
const dark = {
  bg: "#0b0f14",
  panel: "#121821",
  border: "#243042",
  ink: "#e6edf3",
  ink2: "#b4c0cc",
  muted: "#8593a3",
  accent: "#38bdf8",
  accentInk: "#04131c",
  danger: "#f87171",
  warning: "#fbbf24",
  success: "#34d399",
};
const light: typeof dark = {
  bg: "#f6f8fa",
  panel: "#ffffff",
  border: "#d5dde6",
  ink: "#0b1520",
  ink2: "#334155",
  muted: "#5b6878",
  accent: "#0369a1",
  accentInk: "#ffffff",
  danger: "#b91c1c",
  warning: "#92400e",
  success: "#047857",
};
export type Theme = typeof dark;

export function useTheme(): Theme {
  return useColorScheme() === "light" ? light : dark;
}
