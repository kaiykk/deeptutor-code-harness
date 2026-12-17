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
import { Filter, labelOf, money, seconds, type BatchSummary } from './reports'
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
            key={labelOf(name)}
            aria-pressed={status === name}
            onClick={() => update(status === name ? '' : name)}
          >
            <span>
              <b className={tone}>
                <Icon size={16} />
              </b>
              {labelOf(name)}
            </span>
            <strong>{data.counts[name]}</strong>
          </button>
        ))}
      </div>
      <section className={s.card}>
        <div className={s.heading}>
          <h2>
            <Gauge size={17} />
            运行预算
          </h2>
          <b className={s.tag}>
            <RotateCcw size={13} />
            已续跑 {data.resume_count} 次
          </b>
        </div>
        <div className={s.budget}>
          <div className={s.between}>
            <span>
              <strong>{money(data.budget_used_usd)}</strong> / {money(data.budget_cap_usd)} 美元
            </span>
            {budget === null ? '未设预算上限' : '已用 ' + budget.toFixed(2) + '%'}
          </div>
          <progress
            aria-label="已用预算"
            value={data.budget_used_usd}
            max={data.budget_cap_usd || 1}
          />
        </div>
      </section>
      <section className={s.card}>
        <div className={s.heading}>
          <h2>
            <BookCopy size={17} />
            仓库列表
          </h2>
          <div className={s.controls}>
            <label>
              <Search size={15} />
              <input
                type="search"
                aria-label="搜索仓库"
                placeholder="搜索仓库"
                value={q}
                onChange={e => {
                  search(e.target.value)
                  go(0)
                }}
              />
            </label>
            <Filter
              label="全部状态"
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
                  '仓库',
                  '提交版本',
                  '数据集',
                  '状态',
                  '耗时（秒）',
                  '成本（美元）',
                  '隔离原因',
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
                  <td>{labelOf(r.split)}</td>
                  <td>
                    <b className={states.find(([name]) => name === r.status)?.[2]}>
                      {labelOf(r.status)}
                    </b>
                  </td>
                  <td>{seconds(r.elapsed_ms)}</td>
                  <td>{money(r.cost_usd)}</td>
                  <td className={s.reason}>{r.quarantine_reason || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!rows.length && <div className={s.empty}>没有匹配的仓库。</div>}
        <div className={s.pagination}>
          {rows.length ? start + 1 : 0}–{Math.min(start + pageSize, rows.length)}，共 {rows.length}{' '}
          个仓库
          <button
            className={s.button}
            disabled={!page}
            aria-label="上一页"
            onClick={() => go(page - 1)}
          >
            <ChevronLeft size={15} />
          </button>
          <button
            className={s.button}
            disabled={start + pageSize >= rows.length}
            aria-label="下一页"
            onClick={() => go(page + 1)}
          >
            <ChevronRight size={15} />
          </button>
        </div>
      </section>
    </>
  )
}
