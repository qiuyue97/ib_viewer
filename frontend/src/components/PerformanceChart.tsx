import { useEffect, useState } from 'react'
import {
  Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { getPerformance } from '../api'
import type { PerformanceResponse } from '../types'

type Ccy = 'cny' | 'usd'
type Metric = 'ret' | 'pnl'

const sym = (c: Ccy) => (c === 'cny' ? '¥' : '$')

function fmtMoney(n: number, c: Ccy) {
  return `${sym(c)} ${n.toLocaleString('zh-CN', { maximumFractionDigits: 0 })}`
}

export function PerformanceChart({ refreshKey }: { refreshKey?: unknown }) {
  const [ccy, setCcy] = useState<Ccy>('cny')
  const [metric, setMetric] = useState<Metric>('ret')
  const [data, setData] = useState<PerformanceResponse | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    getPerformance(ccy)
      .then((d) => { if (alive) { setData(d); setErr('') } })
      .catch((e) => { if (alive) setErr(String(e)) })
    return () => { alive = false }
  }, [ccy, refreshKey])

  const s = data?.summary
  const rows = data?.series ?? []

  return (
    <div className="bg-white rounded-2xl shadow p-5 space-y-4">
      <div className="flex items-start justify-between flex-wrap gap-2">
        <div>
          <h2 className="text-lg font-semibold text-gray-700">收益曲线</h2>
          {s && (
            <p className="text-xs text-gray-400 mt-0.5">
              截至 {s.as_of}（每日美股收盘后更新，与上方实时数据可能略有差异）
            </p>
          )}
        </div>
        <div className="flex gap-2 text-xs">
          <Seg value={ccy} onChange={setCcy} options={[['cny', 'CNY'], ['usd', 'USD']]} />
          <Seg value={metric} onChange={setMetric}
               options={[['ret', '收益率'], ['pnl', '盈亏金额']]} />
        </div>
      </div>

      {s && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
          <Stat label="首次入金" value={s.first_injection_date ?? '—'} />
          <Stat label="净入金" value={fmtMoney(s.net_contributed, ccy)} />
          <Stat label="累计收益" value={fmtMoney(s.pnl, ccy)}
                color={s.pnl >= 0 ? 'text-green-600' : 'text-red-500'} />
          <Stat label="累计收益率"
                value={`${s.cumulative_return_pct >= 0 ? '+' : ''}${s.cumulative_return_pct.toFixed(2)}%`}
                color={s.cumulative_return_pct >= 0 ? 'text-green-600' : 'text-red-500'} />
        </div>
      )}

      {s && s.pending_contributed > 0 && (
        <p className="text-xs text-amber-600">
          在途入金 {fmtMoney(s.pending_contributed, ccy)}（尚未到账 IB，未计入曲线）
        </p>
      )}

      {err && <p className="text-red-500 text-sm">{err}</p>}

      {rows.length === 0 ? (
        <p className="text-gray-400 text-sm">暂无历史数据（等待 Flex 回填 / 每日快照）</p>
      ) : (
        <ResponsiveContainer width="100%" height={260}>
          <LineChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <XAxis dataKey="d" tick={{ fontSize: 11 }} minTickGap={40} />
            <YAxis
              tick={{ fontSize: 11 }} width={56} domain={['auto', 'auto']}
              tickFormatter={(v) =>
                metric === 'ret' ? `${(+v).toFixed(1)}%` : (+v).toLocaleString('zh-CN')}
            />
            <Tooltip
              formatter={(v: number) => (metric === 'ret' ? `${v.toFixed(2)}%` : fmtMoney(v, ccy))}
              labelFormatter={(l) => `日期 ${l}`}
            />
            <ReferenceLine y={0} stroke="#cbd5e1" strokeDasharray="4 4" />
            <Line type="monotone"
                  dataKey={metric === 'ret' ? 'ret_pct' : 'pnl'}
                  name={metric === 'ret' ? '累计收益率' : '累计盈亏'}
                  stroke="#2563eb" strokeWidth={2} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      )}
    </div>
  )
}

function Seg<T extends string>({ value, onChange, options }: {
  value: T
  onChange: (v: T) => void
  options: [T, string][]
}) {
  return (
    <div className="inline-flex rounded-lg border overflow-hidden">
      {options.map(([v, label]) => (
        <button key={v} type="button" onClick={() => onChange(v)}
          className={value === v ? 'px-2.5 py-1 bg-blue-600 text-white'
                                 : 'px-2.5 py-1 bg-white text-gray-600'}>
          {label}
        </button>
      ))}
    </div>
  )
}

function Stat({ label, value, color = 'text-gray-700' }: {
  label: string
  value: string
  color?: string
}) {
  return (
    <div className="bg-gray-50 rounded-xl p-3">
      <p className="text-gray-400 text-xs mb-1">{label}</p>
      <p className={`text-sm font-bold ${color}`}>{value}</p>
    </div>
  )
}
