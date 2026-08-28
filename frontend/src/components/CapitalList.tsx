import { useEffect, useState } from 'react'
import { listCapital } from '../api'
import type { CapitalInjection } from '../types'

function fmt(n: number) {
  return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

export function CapitalList() {
  const [rows, setRows] = useState<CapitalInjection[]>([])
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    listCapital()
      .then((r) => { if (alive) { setRows(r); setErr('') } })
      .catch((e) => { if (alive) setErr(String(e)) })
    return () => { alive = false }
  }, [])

  return (
    <div className="bg-white rounded-2xl shadow p-5 space-y-3">
      <h2 className="text-lg font-semibold text-gray-700">入金记录</h2>
      {err && <p className="text-red-500 text-sm">{err}</p>}
      {rows.length === 0 ? (
        <p className="text-gray-400 text-sm">暂无记录</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-gray-400 border-b text-left">
              <th className="pb-2 pr-3">日期</th>
              <th className="pb-2 pr-3 text-right">金额 (CNY)</th>
              <th className="pb-2">备注</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="border-b last:border-0">
                <td className="py-2 pr-3">{r.injected_on}</td>
                <td className="py-2 pr-3 text-right font-medium">¥ {fmt(r.amount_cny)}</td>
                <td className="py-2 text-gray-500">{r.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
