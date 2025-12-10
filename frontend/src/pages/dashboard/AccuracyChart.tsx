import { CartesianGrid, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from "recharts";
import type { Dashboard } from "../../api/types";
import { formatDuration } from "../../lib/formatDuration";
import ChartCard from "./ChartCard";
import { AMBER, AXIS, CHART_HEIGHT, GRID, INITIAL_DIMENSION, MUTED, PRIMARY } from "./chartTheme";

const niceMax = (m: number) => (m <= 10 ? Math.ceil(m / 5) * 5 : Math.ceil(m / 10) * 10);
const minutes = (s: number) => Math.round((s / 60) * 10) / 10;

export default function AccuracyChart({ accuracy }: { accuracy: Dashboard["accuracy"] }) {
  const { points, mae_s, within_range_pct } = accuracy;
  const data = points.map((p) => ({ predicted: minutes(p.predicted_s), actual: minutes(p.actual_s), within: p.within }));
  const inside = data.filter((d) => d.within);
  const outside = data.filter((d) => !d.within);
  const max = niceMax(Math.max(1, ...data.flatMap((d) => [d.predicted, d.actual])));
  const empty = points.length === 0 || mae_s == null;
  const pct = within_range_pct == null ? "—" : `${Math.round(within_range_pct)}%`;
  return (
    <ChartCard
      title="Predicted vs actual wait"
      empty={empty}
      legend={
        <ul className="mt-2 flex flex-wrap gap-4 text-sm text-muted">
          <li>
            <span aria-hidden="true" style={{ color: PRIMARY }}>●</span> Within predicted range
          </li>
          <li>
            <span aria-hidden="true" style={{ color: AMBER }}>▲</span> Outside predicted range
          </li>
        </ul>
      }
      caption={mae_s == null ? undefined : `Average error ${formatDuration(mae_s)} · ${pct} within the predicted range`}
    >
      <ResponsiveContainer width="100%" height={CHART_HEIGHT} initialDimension={INITIAL_DIMENSION}>
        <ScatterChart margin={{ top: 8, right: 16, left: -8, bottom: 16 }}>
          <CartesianGrid stroke={GRID} />
          <XAxis type="number" dataKey="predicted" name="Predicted" unit=" min" domain={[0, max]} {...AXIS} label={{ value: "Predicted (min)", position: "insideBottom", offset: -8, fill: MUTED, fontSize: 12 }} />
          <YAxis type="number" dataKey="actual" name="Actual" unit=" min" domain={[0, max]} {...AXIS} />
          <Tooltip cursor={{ strokeDasharray: "3 3" }} />
          <ReferenceLine
            segment={[{ x: 0, y: 0 }, { x: max, y: max }]}
            stroke={MUTED}
            strokeDasharray="5 5"
            label={{ value: "perfect prediction", position: "insideTopLeft", fill: MUTED, fontSize: 12 }}
          />
          <Scatter name="Within range" data={inside} fill={PRIMARY} isAnimationActive={false} />
          <Scatter name="Outside range" data={outside} fill={AMBER} shape="triangle" isAnimationActive={false} />
        </ScatterChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}
