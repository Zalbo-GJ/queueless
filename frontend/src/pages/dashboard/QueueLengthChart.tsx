import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Dashboard } from "../../api/types";
import ChartCard from "./ChartCard";
import { AXIS, CHART_HEIGHT, GRID, INITIAL_DIMENSION, PRIMARY } from "./chartTheme";

const round1 = (n: number) => String(Math.round(n * 10) / 10);

export default function QueueLengthChart({ slots }: { slots: Dashboard["queue_length"] }) {
  const peak = slots.reduce((a, b) => (b.waiting > a.waiting ? b : a), slots[0]);
  return (
    <ChartCard
      title="Queue length through the day"
      empty={slots.length === 0}
      caption={peak && `Busiest at ${peak.time} with ${round1(peak.waiting)} waiting`}
    >
      <ResponsiveContainer width="100%" height={CHART_HEIGHT} initialDimension={INITIAL_DIMENSION}>
        <AreaChart data={slots} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey="time" {...AXIS} minTickGap={24} />
          <YAxis {...AXIS} allowDecimals={false} />
          <Tooltip formatter={(v: number) => [round1(v), "Waiting"]} />
          <Area type="monotone" dataKey="waiting" stroke={PRIMARY} fill={PRIMARY} fillOpacity={0.2} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}
