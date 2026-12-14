import { useState } from 'react'
import { ChartScatter, Table2 } from 'lucide-react'
import type { Slice } from '../../../../../../contracts/eval.types'
import { money, ReportView, Segments, useReport, type ViewProps } from './reports'
import s from './lab.module.css'

const levels = [
  ['B0', 'DeepTutor', '#8290a5'],
  ['B1', 'Hybrid', '#347bd9'],
  ['B2', 'Code-GraphRAG', '#8062d9'],
  ['B3', 'Self-evolution', '#039681'],
  ['B4', 'Smart dispatch', '#cf7728'],
] as const
const cost = 'Cost (USD)',
  latency = 'P95 Latency (ms)'

function matrix(group: Slice) {
  return levels.flatMap(([id, name, color]) => {
    const metric = group[id]
    return metric ? [{ id, name, color, metric, ...metric.pareto }] : []
  })
}

function Pareto({ rows }: { rows: ReturnType<typeof matrix> }) {
  const [axis, setAxis] = useState(cost)
  const [hovered, hover] = useState('')
  const xKey = axis === cost ? 'cost_usd' : 'p95_latency_ms'
  const values = rows.map(r => r[xKey])
  const scores = rows.map(r => r.quality)
  const maximum = Math.max(...values, 0.000001)
  const magnitude = 10 ** Math.floor(Math.log10(maximum / 5))
  const xStep = ([1, 2, 2.5, 5, 10].find(n => n * magnitude >= maximum / 6) ?? 10) * magnitude
  const intervals = Math.ceil(maximum / xStep)
  const top = Math.min(1, Math.ceil((Math.max(...scores) + 0.04) * 10) / 10)
  const bottom = Math.max(0, Math.floor((Math.min(...scores) - 0.04) * 10) / 10)
  const points = rows.map(r => ({
    ...r,
    x: 6 + (88 * r[xKey]) / (intervals * xStep),
    y: 10 + (80 * (top - r.quality)) / (top - bottom),
  }))
  const frontier = points
    .filter(p => !points.some(q => q.x <= p.x && q.y <= p.y && (q.x < p.x || q.y < p.y)))
    .sort((a, b) => a.x - b.x)
  const selected = points.find(p => p.id === hovered)
  return (
    <section className={s.card}>
      <div className={s.heading}>
        <h2>
          <ChartScatter size={18} />
          Pareto frontier
        </h2>
        <Segments label="Horizontal axis" items={[cost, latency]} value={axis} onChange={setAxis} />
      </div>
      <div className={s.plot}>
        <span className={s.yAxis}>Composite Quality Score</span>
        {Array.from({ length: 5 }, (_, i) => (
          <div key={i} className={s.gridLine} style={{ top: 10 + 20 * i + '%' }}>
            <span>{(top - ((top - bottom) * i) / 4).toFixed(2)}</span>
          </div>
        ))}
        {Array.from({ length: intervals + 1 }, (_, i) => (
          <div key={i} className={s.tick} style={{ left: 6 + (88 * i) / intervals + '%' }}>
            <span>
              {axis === cost
                ? '$' + Number((xStep * i).toPrecision(4))
                : (xStep * i).toLocaleString('en-US', { maximumSignificantDigits: 5 })}
            </span>
          </div>
        ))}
        <svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
          <polyline
            points={frontier.map(p => [p.x, p.y].join(',')).join(' ')}
            stroke="var(--green)"
            strokeDasharray="5 4"
            strokeWidth="1.6"
            vectorEffect="non-scaling-stroke"
            fill="none"
          />
        </svg>
        {points.map((p, i) => {
          const near = points
            .slice(0, i)
            .filter(q => Math.abs(q.x - p.x) < 6 && Math.abs(q.y - p.y) < 12).length
          return (
            <button
              key={p.id}
              className={s.point}
              aria-label={p.id + ' ' + p.name}
              style={{ left: p.x + '%', top: p.y + '%', color: p.color }}
              onMouseEnter={() => hover(p.id)}
              onMouseLeave={() => hover('')}
              onFocus={() => hover(p.id)}
              onBlur={() => hover('')}
              onClick={() => hover(p.id)}
            >
              <b style={{ left: near % 2 ? -36 : 21, top: Math.floor(near / 2) * 19 - 1 }}>
                {p.id}
              </b>
            </button>
          )
        })}
        {selected && (
          <div
            role="tooltip"
            className={s.tooltip}
            style={{
              top: Math.max(0, Math.min(48, selected.y - 22)) + '%',
              left: selected.x + '%',
              transform: selected.x > 60 ? 'translateX(calc(-100% - 18px))' : 'translateX(18px)',
            }}
          >
            <strong>
              {selected.id} · {selected.name}
            </strong>
            <span>
              Quality <b>{selected.quality}</b>
            </span>
            <span>
              Avg cost <b>{money(selected.cost_usd)}</b>
            </span>
            <span>
              P95 latency <b>{selected.p95_latency_ms} ms</b>
            </span>
          </div>
        )}
      </div>
      <div className={s.xAxis}>{axis}</div>
    </section>
  )
}

function Comparison({ group }: { group: Slice }) {
  const rows = matrix(group)
  return (
    <>
      <Pareto rows={rows} />
      <section className={s.card}>
        <div className={s.heading}>
          <h2>
            <Table2 size={17} />
            Ablation matrix
          </h2>
          <code className={s.muted}>
            {group.repo_id} · {group.split} · {group.category}
          </code>
        </div>
        <div className={s.tableWrap}>
          <table>
            <thead>
              <tr>
                <th>Variant</th>
                <th>Mean ± std</th>
                <th>Repeats</th>
                <th>Win / Tie / Loss</th>
                <th>Avg cost (USD)</th>
                <th>P95 latency (ms)</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({ id, name, color, metric, cost_usd, p95_latency_ms }) => {
                const pair = 'paired' in metric ? metric.paired : null
                return (
                  <tr key={id}>
                    <td>
                      <div className={s.variant}>
                        <b style={{ color }}>{id}</b>
                        {name}
                      </div>
                    </td>
                    <td>
                      <strong>
                        {metric.mean.toLocaleString('en-US', {
                          minimumFractionDigits: 2,
                          maximumFractionDigits: 10,
                        })}
                      </strong>{' '}
                      <span className={s.muted}>± {metric.std}</span>
                    </td>
                    <td>{metric.repeats}</td>
                    <td>
                      {pair ? (
                        <div className={s.pair}>
                          <b className={s.green}>{pair.win}</b>
                          <b className={s.tag}>{pair.tie}</b>
                          <b className={s.red}>{pair.loss}</b>vs {pair.against}
                        </div>
                      ) : (
                        <span className={s.muted}>Baseline</span>
                      )}
                    </td>
                    <td>{money(cost_usd)}</td>
                    <td>{p95_latency_ms.toLocaleString('en-US')}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}

export default function Overview({
  mode,
  repo,
  preview,
  initialSplit,
}: ViewProps & { initialSplit?: Slice['split'] }) {
  const [split, setSplit] = useState(initialSplit === 'holdout' ? 'Holdout' : 'Dev')
  const [category, setCategory] = useState('ALL')
  const summary = useReport('summary', mode, {
    repo_id: repo,
    split: split.toLowerCase(),
    category,
  })
  return (
    <>
      {!(summary.value && 'status' in summary.value) && (
        <div className={s.filters}>
          <span>Split</span>
          <Segments label="Split" items={['Dev', 'Holdout']} value={split} onChange={setSplit} />
          <span>Category</span>
          <Segments
            label="Category"
            items={['ALL', 'C1', 'C2', 'C3', 'C4']}
            value={category}
            onChange={setCategory}
          />
        </div>
      )}
      <ReportView resource={summary} preview={preview}>
        {data => data.groups.map(group => <Comparison key={group.repo_id} group={group} />)}
      </ReportView>
    </>
  )
}
