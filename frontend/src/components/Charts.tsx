import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  BarChart,
  Bar,
} from "recharts";
import { useRub } from "../hooks/useApp";
const axis = {
  axisLine: false,
  tickLine: false,
  fontSize: 11,
  tickMargin: 10,
  stroke: "var(--muted)",
};
const style = {
  background: "var(--card)",
  border: "1px solid var(--border)",
  borderRadius: 12,
  fontSize: 12,
};
export function Lines({
  rows,
  primary = "Текущая цена",
  secondary = "Базовая цена",
}: {
  rows: { label: string; first: number; second: number }[];
  primary?: string;
  secondary?: string;
}) {
  const rub = useRub();
  return (
    <>
      <div className="legend">
        <span>{primary}</span>
        <span>{secondary}</span>
      </div>
      <div className="plot">
        <ResponsiveContainer
          width="100%"
          height="100%"
          minWidth={0}
          initialDimension={{ width: 450, height: 205 }}
        >
          <AreaChart
            data={rows}
            margin={{ left: 0, right: 16, top: 10, bottom: 4 }}
          >
            <defs>
              <linearGradient id="fade" x1="0" x2="0" y1="0" y2="1">
                <stop offset="0%" stopColor="#0aba87" stopOpacity=".24" />
                <stop offset="100%" stopColor="#0aba87" stopOpacity=".01" />
              </linearGradient>
            </defs>
            <CartesianGrid
              vertical={false}
              stroke="var(--border)"
              strokeDasharray="4 4"
            />
            <XAxis dataKey="label" {...axis} minTickGap={25} />
            <YAxis
              {...axis}
              domain={["auto", "auto"]}
              width={55}
              tickFormatter={(v) => v + " ₽"}
            />
            <Tooltip
              contentStyle={style}
              formatter={(v) => rub(Number(v), true)}
            />
            <Area
              dataKey="second"
              name={secondary}
              type={primary === "Сценарий A" ? "linear" : "monotone"}
              stroke="#99a8bd"
              strokeWidth={2}
              strokeDasharray="5 5"
              fill="none"
              dot={rows.length === 1}
              isAnimationActive={false}
            />
            <Area
              dataKey="first"
              name={primary}
              type={primary === "Сценарий A" ? "linear" : "monotone"}
              stroke="#04ab80"
              strokeWidth={2.8}
              fill="url(#fade)"
              dot={rows.length === 1}
              activeDot={{ r: 5 }}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </>
  );
}
export function Bars({
  rows,
  unit,
}: {
  rows: { name: string; value: number }[];
  unit: string;
}) {
  return (
    <div className="plot">
      <ResponsiveContainer
        width="100%"
        height="100%"
        initialDimension={{ width: 400, height: 210 }}
      >
        <BarChart data={rows} layout="vertical" margin={{ right: 12 }}>
          <XAxis type="number" {...axis} />
          <YAxis type="category" dataKey="name" width={113} {...axis} />
          <Tooltip
            contentStyle={style}
            cursor={{ fill: "var(--bg)" }}
            formatter={(v) => Number(v).toLocaleString("ru") + " " + unit}
          />
          <Bar
            dataKey="value"
            fill="#05af84"
            radius={[0, 6, 6, 0]}
            barSize={20}
            name="Всего"
            isAnimationActive={false}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
export function Spark({ values, color }: { values: number[]; color: string }) {
  const low = Math.min(...values),
    range = Math.max(...values) - low || 1;
  const pts = values.map((v, i) => [
    (i * 88) / (values.length - 1 || 1),
    32 - ((v - low) / range) * 26,
  ]);
  const path = pts
    .map(([x, y], i) =>
      i
        ? "C " +
          (x + pts[i - 1][0]) / 2 +
          " " +
          pts[i - 1][1] +
          ", " +
          (x + pts[i - 1][0]) / 2 +
          " " +
          y +
          ", " +
          x +
          " " +
          y
        : "M0 " + y,
    )
    .join(" ");
  return (
    <svg className="spark" viewBox="0 0 90 40" aria-hidden="true">
      <defs>
        <linearGradient id={color} x2="0" y2="1">
          <stop stopColor="currentColor" stopOpacity=".2" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={path + " V40 H0 Z"} fill={"url(#" + color + ")"} />
      <path
        d={path}
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      />
    </svg>
  );
}
