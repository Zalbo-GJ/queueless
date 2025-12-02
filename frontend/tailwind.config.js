/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        display: ["'Instrument Serif'", "ui-serif", "Georgia", "serif"],
        sans: ["'Plus Jakarta Sans'", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
      },
      colors: {
        // semantic tokens — values live in src/index.css
        primary: {
          DEFAULT: "rgb(var(--color-primary) / <alpha-value>)",
          hover: "rgb(var(--color-primary-hover) / <alpha-value>)",
          soft: "rgb(var(--color-primary-soft) / <alpha-value>)",
          ink: "rgb(var(--color-primary-ink) / <alpha-value>)",
        },
        canvas: "rgb(var(--color-canvas) / <alpha-value>)",
        surface: "rgb(var(--color-surface) / <alpha-value>)",
        "on-primary": "rgb(var(--color-on-primary) / <alpha-value>)",
        // palette scales flip in dark mode (values in src/index.css)
        slate: { 50: "rgb(var(--slate-50) / <alpha-value>)", 100: "rgb(var(--slate-100) / <alpha-value>)", 200: "rgb(var(--slate-200) / <alpha-value>)", 300: "rgb(var(--slate-300) / <alpha-value>)", 400: "rgb(var(--slate-400) / <alpha-value>)", 500: "rgb(var(--slate-500) / <alpha-value>)", 600: "rgb(var(--slate-600) / <alpha-value>)", 700: "rgb(var(--slate-700) / <alpha-value>)", 800: "rgb(var(--slate-800) / <alpha-value>)", 900: "rgb(var(--slate-900) / <alpha-value>)", 950: "rgb(var(--slate-950) / <alpha-value>)" },
        emerald: { 50: "rgb(var(--emerald-50) / <alpha-value>)", 100: "rgb(var(--emerald-100) / <alpha-value>)", 200: "rgb(var(--emerald-200) / <alpha-value>)", 300: "rgb(var(--emerald-300) / <alpha-value>)", 400: "rgb(var(--emerald-400) / <alpha-value>)", 500: "rgb(var(--emerald-500) / <alpha-value>)", 600: "rgb(var(--emerald-600) / <alpha-value>)", 700: "rgb(var(--emerald-700) / <alpha-value>)", 800: "rgb(var(--emerald-800) / <alpha-value>)", 900: "rgb(var(--emerald-900) / <alpha-value>)", 950: "rgb(var(--emerald-950) / <alpha-value>)" },
        amber: { 50: "rgb(var(--amber-50) / <alpha-value>)", 100: "rgb(var(--amber-100) / <alpha-value>)", 200: "rgb(var(--amber-200) / <alpha-value>)", 300: "rgb(var(--amber-300) / <alpha-value>)", 400: "rgb(var(--amber-400) / <alpha-value>)", 500: "rgb(var(--amber-500) / <alpha-value>)", 600: "rgb(var(--amber-600) / <alpha-value>)", 700: "rgb(var(--amber-700) / <alpha-value>)", 800: "rgb(var(--amber-800) / <alpha-value>)", 900: "rgb(var(--amber-900) / <alpha-value>)", 950: "rgb(var(--amber-950) / <alpha-value>)" },
        red: { 50: "rgb(var(--red-50) / <alpha-value>)", 100: "rgb(var(--red-100) / <alpha-value>)", 200: "rgb(var(--red-200) / <alpha-value>)", 300: "rgb(var(--red-300) / <alpha-value>)", 400: "rgb(var(--red-400) / <alpha-value>)", 500: "rgb(var(--red-500) / <alpha-value>)", 600: "rgb(var(--red-600) / <alpha-value>)", 700: "rgb(var(--red-700) / <alpha-value>)", 800: "rgb(var(--red-800) / <alpha-value>)", 900: "rgb(var(--red-900) / <alpha-value>)", 950: "rgb(var(--red-950) / <alpha-value>)" },
        ink: "rgb(var(--color-ink) / <alpha-value>)",
        muted: "rgb(var(--color-muted) / <alpha-value>)",
        line: "rgb(var(--color-line) / <alpha-value>)",
      },
      boxShadow: {
        card: "0 1px 2px rgb(17 19 34 / 0.03), 0 8px 24px -12px rgb(17 19 34 / 0.08)",
        lift: "0 2px 6px rgb(17 19 34 / 0.05), 0 24px 48px -16px rgb(55 48 163 / 0.22)",
      },
      keyframes: {
        "fade-up": { from: { opacity: "0", transform: "translateY(8px)" }, to: { opacity: "1", transform: "none" } },
      },
      animation: { "fade-up": "fade-up 240ms ease-out both" },
    },
  },
  plugins: [],
};
