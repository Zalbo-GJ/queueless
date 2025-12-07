import { Icon, buttonCls, type IconName } from "../ui";
import { useTheme, type ThemePref } from "./theme";

const NEXT: Record<ThemePref, ThemePref> = { system: "light", light: "dark", dark: "system" };
const ICON: Record<ThemePref, IconName> = { system: "monitor", light: "sun", dark: "moon" };
const LABEL: Record<ThemePref, string> = { system: "System", light: "Light", dark: "Dark" };

/** One button that cycles the colour theme: System → Light → Dark. */
export default function ThemeToggle({ withLabel = false, className = "" }: { withLabel?: boolean; className?: string }) {
  const [pref, setPref] = useTheme();
  return (
    <button
      type="button"
      onClick={() => setPref(NEXT[pref])}
      aria-label={`Theme: ${LABEL[pref]}. Switch to ${LABEL[NEXT[pref]]}`}
      title={`Theme: ${LABEL[pref]}`}
      className={buttonCls("ghost", "md", `min-w-11 px-3 text-sm ${className}`)}
    >
      <Icon name={ICON[pref]} className="h-[18px] w-[18px]" />
      {withLabel && <span aria-hidden="true">{LABEL[pref]} theme</span>}
    </button>
  );
}
