export const PRIMARY = "rgb(var(--color-primary))";
export const MUTED = "rgb(var(--color-muted))";
export const GRID = "rgb(var(--color-line))";
export const AMBER = "#d97706";
export const CHART_HEIGHT = 240;
// Gives ResponsiveContainer a size before layout (and in jsdom) so it never warns about 0 width/height.
export const INITIAL_DIMENSION = { width: 600, height: CHART_HEIGHT };
export const AXIS = { stroke: MUTED, fontSize: 12, tickLine: false } as const;
