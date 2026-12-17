import { useEffect, useState, type ReactNode } from 'react'
import { ArrowRight, FileCode2, FolderOpen, RefreshCw } from 'lucide-react'
import { apiFetch } from '@/shared/api/client'
import type {
  BatchSummary,
  EvalSummary,
  EvolutionHistory,
  PendingRun,
  TraceRecord,
} from '../../../../../../contracts/eval.types'
import s from './lab.module.css'
import { labelOf } from './presentation'

export { labelOf, money, score, seconds } from './presentation'

export type Mode = EvalSummary['mode']
export type { BatchSummary, TraceRecord }
interface Reports {
  summary: EvalSummary
  traces: TraceRecord[]
  evolution: EvolutionHistory
  batch: BatchSummary
}

type Result<T> = { url: string; value: T | PendingRun | null } | { url: string; error: true }

// Retry the GET once. Provenance and JSON checks stay outside the retry boundary.
async function fetchReport(url: string, signal: AbortSignal) {
  const request = () => apiFetch(url, { cache: 'no-store', signal })
  try {
    const response = await request()
    if (![500, 502, 503, 504].includes(response.status)) return response
  } catch (error) {
    if (signal.aborted || (error instanceof Error && error.name === 'AbortError')) throw error
  }
  await new Promise(resolve => setTimeout(resolve, 150))
  signal.throwIfAborted()
  return request()
}

export function useReport<K extends keyof Reports>(
  name: K,
  mode: Mode,
  filters: Record<string, string> = {}
) {
  const query = new URLSearchParams({ mode })
  for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value)
  const url = '/api/code-harness/eval-lab/' + name + '?' + query
  const [result, setResult] = useState<Result<Reports[K]>>()
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    async function read() {
      const response = await fetchReport(url, controller.signal)
      const preview = mode === 'preview'
      if (
        !response.ok ||
        response.headers.get('X-CodeTutor-Data-Mode') !== mode ||
        (response.headers.get('X-CodeTutor-Contract-Preview') === 'true') !== preview
      )
        throw Error()
      if (name === 'summary' && response.status === 204) return null
      const data: Reports[K] | PendingRun = await response.json()
      const rows = Array.isArray(data) ? data : [data]
      if (
        rows.some(row => row.mode !== mode || row.is_contract_preview !== preview) ||
        (Array.isArray(data) !== (name === 'traces') && !('status' in data))
      )
        throw Error()
      return data
    }
    read()
      .then(value => {
        if (!controller.signal.aborted) setResult({ url, value })
      })
      .catch(() => {
        if (!controller.signal.aborted) setResult({ url, error: true })
      })
    return () => controller.abort()
  }, [url, mode, name, attempt])
  // Ignore the previous query synchronously, including before the effect runs.
  const current = result?.url === url ? result : undefined
  return {
    value: current && 'value' in current ? current.value : undefined,
    error: !!current && 'error' in current,
    retry: () => {
      setResult(undefined)
      setAttempt(n => n + 1)
    },
  }
}

export function ReportView<T extends Reports[keyof Reports]>({
  resource,
  preview,
  children,
}: {
  resource: { value: T | PendingRun | null | undefined; error: boolean; retry: () => void }
  preview: () => void
  children: (data: T) => ReactNode
}) {
  const { value, error, retry } = resource
  if (error)
    return (
      <div role="alert" className={s.empty}>
        <h2>报告加载失败</h2>
        请检查本地服务和报告格式。
        <button className={s.button} onClick={retry}>
          <RefreshCw size={15} />
          重试
        </button>
      </div>
    )
  if (value === undefined)
    return (
      <div role="status" aria-label="正在加载报告" className={s.skeleton}>
        <div />
        <div />
        <div />
      </div>
    )
  if (value === null)
    return <div className={s.empty}>当前仓库和数据集没有匹配结果，请更换筛选条件。</div>
  if ('status' in value)
    return (
      <div className={s.pending}>
        <div className={s.illustration} aria-hidden="true">
          <svg viewBox="0 0 180 106" fill="none" strokeWidth="1.6">
            <rect
              x="65"
              y="19"
              width="61"
              height="76"
              rx="8"
              fill="var(--tint)"
              stroke="currentColor"
              transform="rotate(13 96 56)"
            />
            <rect
              x="51"
              y="10"
              width="65"
              height="81"
              rx="8"
              fill="var(--paper)"
              stroke="currentColor"
              transform="rotate(-7 83 50)"
            />
            <g transform="rotate(-7 83 50)" stroke="currentColor" strokeLinecap="round">
              <path d="M64 25h22M64 32h11M64 73h38" opacity=".55" strokeWidth="3" />
              <path d="M65 61l13-12 10 6 14-14" />
              {[
                [65, 61],
                [78, 49],
                [88, 55],
                [102, 41],
              ].map(([x, y]) => (
                <circle key={x} cx={x} cy={y} fill="var(--paper)" r="3" />
              ))}
            </g>
            <path d="M25 53h10m-5-5v10m112-37h12m-6-6v12" stroke="currentColor" />
          </svg>
        </div>
        <span className={s.tag}>PENDING_RUN</span>
        <h2>等待评测运行</h2>
        <p>评测程序写入本视图的报告后，这里会显示真实结果。</p>
        <div className={s.files}>
          <strong>
            <FolderOpen size={16} /> reports/
          </strong>
          {['summary.json', 'traces.jsonl', 'evolution.json', 'batch.json'].map(file => (
            <span key={file}>
              <FileCode2 size={14} />
              {file}
            </span>
          ))}
        </div>
        <button className={s.primary} onClick={preview}>
          查看契约预览 <ArrowRight size={16} />
        </button>
      </div>
    )
  return children(value)
}

export function Filter({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: string
  options: string[]
  onChange: (value: string) => void
}) {
  return (
    <select aria-label={label} value={value} onChange={e => onChange(e.target.value)}>
      <option value="">{label}</option>
      {options.map(item => (
        <option key={item} value={item}>
          {labelOf(item)}
        </option>
      ))}
    </select>
  )
}

export function Segments({
  label,
  items,
  value,
  onChange,
}: {
  label: string
  items: string[]
  value: string
  onChange: (item: string) => void
}) {
  return (
    <div role="group" aria-label={label} className={s.segments}>
      {items.map(item => (
        <button key={item} aria-pressed={item === value} onClick={() => onChange(item)}>
          {labelOf(item)}
        </button>
      ))}
    </div>
  )
}

export type ViewProps = { mode: Mode; repo: string; preview: () => void }
