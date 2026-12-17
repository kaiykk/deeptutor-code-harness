import { useState } from 'react'
import { ChartScatter, Table2 } from 'lucide-react'
import type { Slice } from '../../../../../../contracts/eval.types'
import {
  labelOf,
  money,
  score,
  seconds,
  ReportView,
  Segments,
  useReport,
  type ViewProps,
} from './reports'
import s from './lab.module.css'

const levels = [
  ['B0', 'DeepTutor 原生', '#8290a5'],
  ['B1', '混合检索', '#347bd9'],
  ['B2', '代码图检索', '#8062d9'],
  ['B3', '自进化', '#039681'],
  ['B4', '智能分流', '#cf7728'],
] as const
const cost = '成本（美元）',
  latency = 'P95 延迟（秒）'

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
          帕累托前沿
        </h2>
        <Segments label="横轴" items={[cost, latency]} value={axis} onChange={setAxis} />
      </div>
      <div className={s.plot}>
        <span className={s.yAxis}>综合主分</span>
        {Array.from({ length: 5 }, (_, i) => (
          <div key={i} className={s.gridLine} style={{ top: 10 + 20 * i + '%' }}>
            <span>{(top - ((top - bottom) * i) / 4).toFixed(2)}</span>
          </div>
        ))}
        {Array.from({ length: intervals + 1 }, (_, i) => (
          <div key={i} className={s.tick} style={{ left: 6 + (88 * i) / intervals + '%' }}>
            <span>{axis === cost ? money(xStep * i) : ((xStep * i) / 1000).toFixed(2)}</span>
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
              综合主分 <b>{score(selected.quality)}</b>
            </span>
            <span>
              平均成本 <b>{money(selected.cost_usd)}</b>
            </span>
            <span>
              P95 延迟 <b>{seconds(selected.p95_latency_ms)}</b>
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
            消融对照表
          </h2>
          <code className={s.muted}>
            {group.repo_id} · {labelOf(group.split)} · {labelOf(group.category)}
          </code>
        </div>
        <div className={s.tableWrap}>
          <table>
            <thead>
              <tr>
                <th>方案</th>
                <th>主分均值 ± 标准差</th>
                <th>重复次数</th>
                <th>胜 / 平 / 负</th>
                <th>平均成本（美元）</th>
                <th>P95 延迟（秒）</th>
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
                      <strong>{score(metric.mean)}</strong>{' '}
                      <span className={s.muted}>± {score(metric.std)}</span>
                    </td>
                    <td>{metric.repeats}</td>
                    <td>
                      {pair ? (
                        <div className={s.pair}>
                          <b className={s.green}>{pair.win}</b>
                          <b className={s.tag}>{pair.tie}</b>
                          <b className={s.red}>{pair.loss}</b>对比 {pair.against}
                        </div>
                      ) : (
                        <span className={s.muted}>基线</span>
                      )}
                    </td>
                    <td>{money(cost_usd)}</td>
                    <td>{seconds(p95_latency_ms)}</td>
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
          <span>数据集</span>
          <Segments label="数据集" items={['Dev', 'Holdout']} value={split} onChange={setSplit} />
          <span>题型</span>
          <Segments
            label="题型"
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
