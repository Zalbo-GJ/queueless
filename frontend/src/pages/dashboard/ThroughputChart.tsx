import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import ChartCard from "./ChartCard";
import { AXIS, CHART_HEIGHT, GRID, INITIAL_DIMENSION, PRIMARY } from "./chartTheme";

export default function ThroughputChart({ perHour }: { perHour: number[] }) {
  const first = perHour.findIndex((n) => n > 0);
  const last = perHour.length - 1 - [...perHour].reverse().findIndex((n) => n > 0);
  const data =
    first < 0
      ? []
      : perHour.slice(first, last + 1).map((served, i) => ({ hour: `${String(first + i).padStart(2, "0")}:00`, served }));
  const total = perHour.reduce((a, b) => a + b, 0);
  return (
    <ChartCard title="Served per hour" empty={data.length === 0} caption={`${total} served`}>
      <ResponsiveContainer width="100%" height={CHART_HEIGHT} initialDimension={INITIAL_DIMENSION}>
        <BarChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey="hour" {...AXIS} />
          <YAxis {...AXIS} allowDecimals={false} />
          <Tooltip formatter={(v: number) => [v, "Served"]} />
          <Bar dataKey="served" fill={PRIMARY} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}
