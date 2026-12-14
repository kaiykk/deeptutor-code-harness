import { useState } from 'react'
import {
  Archive,
  BookCopy,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  Clock3,
  Gauge,
  Loader,
  RotateCcw,
  Search,
  ShieldAlert,
} from 'lucide-react'
import { Filter, money, type BatchSummary } from './reports'
import s from './lab.module.css'

const states = [
  ['PENDING', Clock3, s.tag],
  ['RUNNING', Loader, s.blue],
  ['INDEXED', Archive, s.violet],
  ['DONE', CircleCheck, s.green],
  ['QUARANTINED', ShieldAlert, s.red],
] as const
const pageSize = 12

export default function Batch({ data, repo }: { data: BatchSummary; repo: string }) {
  const [page, go] = useState(0)
  const [status, filter] = useState('')
  const [q, search] = useState('')
  const budget = data.budget_cap_usd > 0 ? (100 * data.budget_used_usd) / data.budget_cap_usd : null
  const rows = data.repos.filter(
    r =>
      (!repo || r.repo_id === repo) &&
      (!status || status === r.status) &&
      r.repo_id.toLowerCase().includes(q.trim().toLowerCase())
  )
  const start = page * pageSize
  const update = (val: string) => {
    filter(val)
    go(0)
  }
  return (
    <>
      <div className={s.stats}>
        {states.map(([name, Icon, tone]) => (
          <button
            className={s.card}
            key={name}
            aria-pressed={status === name}
            onClick={() => update(status === name ? '' : name)}
          >
            <span>
              <b className={tone}>
                <Icon size={16} />
              </b>
              {name}
            </span>
            <strong>{data.counts[name]}</strong>
          </button>
        ))}
      </div>
      <section className={s.card}>
        <div className={s.heading}>
          <h2>
            <Gauge size={17} />
            Run budget
          </h2>
          <b className={s.tag}>
            <RotateCcw size={13} />
            Resumes · {data.resume_count}
          </b>
        </div>
        <div className={s.budget}>
          <div className={s.between}>
            <span>
              <strong>{money(data.budget_used_usd)}</strong> / {money(data.budget_cap_usd)} USD
            </span>
            {budget === null ? 'No positive cap' : Number(budget.toFixed(2)) + '% used'}
          </div>
          <progress
            aria-label="Budget used"
            value={data.budget_used_usd}
            max={data.budget_cap_usd || 1}
          />
        </div>
      </section>
      <section className={s.card}>
        <div className={s.heading}>
          <h2>
            <BookCopy size={17} />
            Repositories
          </h2>
          <div className={s.controls}>
            <label>
              <Search size={15} />
              <input
                type="search"
                aria-label="Search repositories"
                placeholder="Search repositories"
                value={q}
                onChange={e => {
                  search(e.target.value)
                  go(0)
                }}
              />
            </label>
            <Filter
              label="All statuses"
              value={status}
              onChange={update}
              options={states.map(([name]) => name)}
            />
          </div>
        </div>
        <div className={s.tableWrap}>
          <table>
            <thead>
              <tr>
                {[
                  'Repository',
                  'Commit',
                  'Split',
                  'Status',
                  'Elapsed (ms)',
                  'Cost (USD)',
                  'Quarantine reason',
                ].map(h => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.slice(start, start + pageSize).map(r => (
                <tr key={r.repo_id}>
                  <td>
                    <strong>{r.repo_id}</strong>
                  </td>
                  <td>
                    <code title={r.commit_sha}>{r.commit_sha.slice(0, 8)}</code>
                  </td>
                  <td>{r.split}</td>
                  <td>
                    <b className={states.find(([name]) => name === r.status)?.[2]}>{r.status}</b>
                  </td>
                  <td>{r.elapsed_ms.toLocaleString('en-US')}</td>
                  <td>{money(r.cost_usd)}</td>
                  <td className={s.reason}>{r.quarantine_reason || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!rows.length && <div className={s.empty}>No matching repositories.</div>}
        <div className={s.pagination}>
          {rows.length ? start + 1 : 0}–{Math.min(start + pageSize, rows.length)} of {rows.length}
          <button
            className={s.button}
            disabled={!page}
            aria-label="Previous page"
            onClick={() => go(page - 1)}
          >
            <ChevronLeft size={15} />
          </button>
          <button
            className={s.button}
            disabled={start + pageSize >= rows.length}
            aria-label="Next page"
            onClick={() => go(page + 1)}
          >
            <ChevronRight size={15} />
          </button>
        </div>
      </section>
    </>
  )
}
