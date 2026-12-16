import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { fmtTime } from '../api'

const tooltipStyle = {
  backgroundColor: '#0b1322',
  border: '1px solid rgba(255,255,255,0.08)',
  borderRadius: 12,
  fontSize: 11,
  color: '#e2e8f0',
  boxShadow: '0 12px 30px rgba(0,0,0,0.45)',
}

export interface TrafficPoint {
  ts: string
  download_mbps: number
  upload_mbps: number
  latency_ms?: number | null
}

export function TrafficChart({ data, height = 260 }: { data: TrafficPoint[]; height?: number }) {
  if (!data.length) {
    return (
      <div className="flex items-center justify-center text-xs text-slate-600" style={{ height }}>
        Waiting for live samples…
      </div>
    )
  }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <defs>
          <linearGradient id="down" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#22d3ee" stopOpacity={0.35} />
            <stop offset="100%" stopColor="#22d3ee" stopOpacity={0.02} />
          </linearGradient>
          <linearGradient id="up" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#3b82f6" stopOpacity={0.3} />
            <stop offset="100%" stopColor="#3b82f6" stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke="rgba(255,255,255,0.05)" vertical={false} />
        <XAxis
          dataKey="ts"
          tickFormatter={fmtTime}
          tick={{ fill: '#64748b', fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          minTickGap={48}
        />
        <YAxis
          tick={{ fill: '#64748b', fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          tickFormatter={(v) => `${Number(v).toFixed(1)}`}
          width={48}
        />
        <Tooltip
          contentStyle={tooltipStyle}
          labelFormatter={(v) => new Date(String(v)).toLocaleTimeString()}
          formatter={(value: number, name: string) => [`${Number(value).toFixed(2)} Mbps`, name]}
        />
        <Legend
          iconType="circle"
          iconSize={7}
          wrapperStyle={{ fontSize: 11, color: '#94a3b8', paddingTop: 6 }}
        />
        <Area
          type="monotone"
          dataKey="download_mbps"
          name="Download"
          stroke="#22d3ee"
          strokeWidth={1.8}
          fill="url(#down)"
          isAnimationActive={false}
          dot={false}
        />
        <Area
          type="monotone"
          dataKey="upload_mbps"
          name="Upload"
          stroke="#3b82f6"
          strokeWidth={1.6}
          fill="url(#up)"
          isAnimationActive={false}
          dot={false}
        />
      </AreaChart>
    </ResponsiveContainer>
  )
}

export function LatencyChart({ data, height = 200 }: { data: TrafficPoint[]; height?: number }) {
  const points = data.filter((p) => p.latency_ms !== null && p.latency_ms !== undefined)
  if (!points.length) {
    return (
      <div className="flex items-center justify-center text-xs text-slate-600" style={{ height }}>
        No latency samples yet
      </div>
    )
  }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={points} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid stroke="rgba(255,255,255,0.05)" vertical={false} />
        <XAxis
          dataKey="ts"
          tickFormatter={fmtTime}
          tick={{ fill: '#64748b', fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          minTickGap={48}
        />
        <YAxis
          tick={{ fill: '#64748b', fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          width={48}
          unit=" ms"
        />
        <Tooltip
          contentStyle={tooltipStyle}
          labelFormatter={(v) => new Date(String(v)).toLocaleTimeString()}
          formatter={(value: number) => [`${Number(value).toFixed(1)} ms`, 'Latency']}
        />
        <Line
          type="monotone"
          dataKey="latency_ms"
          stroke="#a78bfa"
          strokeWidth={1.8}
          dot={false}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  )
}

export function DailyUsageChart({
  data,
  height = 200,
}: {
  data: { day: string; bytes: number }[]
  height?: number
}) {
  if (!data.length) {
    return (
      <div className="flex items-center justify-center text-xs text-slate-600" style={{ height }}>
        Usage history is not available from this router
      </div>
    )
  }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 8, right: 8, left: -6, bottom: 0 }}>
        <defs>
          <linearGradient id="usage" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#3b82f6" stopOpacity={0.35} />
            <stop offset="100%" stopColor="#3b82f6" stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke="rgba(255,255,255,0.05)" vertical={false} />
        <XAxis
          dataKey="day"
          tick={{ fill: '#64748b', fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          tickFormatter={(v) => String(v).slice(5)}
        />
        <YAxis
          tick={{ fill: '#64748b', fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          tickFormatter={(v) => `${(Number(v) / 1e9).toFixed(1)}G`}
          width={48}
        />
        <Tooltip
          contentStyle={tooltipStyle}
          formatter={(value: number) => [`${(Number(value) / 1e9).toFixed(2)} GB`, 'Traffic']}
        />
        <Area
          type="monotone"
          dataKey="bytes"
          stroke="#3b82f6"
          strokeWidth={1.6}
          fill="url(#usage)"
          isAnimationActive={false}
          dot={false}
        />
      </AreaChart>
    </ResponsiveContainer>
  )
}
