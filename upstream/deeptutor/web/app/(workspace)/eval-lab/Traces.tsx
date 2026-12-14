import { useState } from 'react'
import {
  CheckCircle2,
  CircleX,
  FileCode2,
  GitFork,
  ListFilter,
  ReceiptText,
  ScanSearch,
  Waypoints,
} from 'lucide-react'
import type { GraphNode } from '../../../../../../contracts/eval.types'
import { Filter, money, ReportView, useReport, type TraceRecord, type ViewProps } from './reports'
import s from './lab.module.css'

const location = (n: GraphNode | TraceRecord['citations'][number]) =>
  n.file_path + ':' + n.start_line + '-' + n.end_line
const short = (text: string) => (text.length > 25 ? text.slice(0, 22) + '…' : text)

function Graph({
  trace,
  node,
  select,
}: {
  trace: TraceRecord
  node?: GraphNode
  select: (n: GraphNode) => void
}) {
  const { nodes, edges } = trace.graph
  const positions = new Map(nodes.map((n, i) => [n.node_id, i]))
  const gap = 148
  const height = Math.max(270, nodes.length * gap)
  const y = (i: number) => height / 2 + (i - (nodes.length - 1) / 2) * gap
  const connected = (e: (typeof edges)[number]) =>
    e.source_id === node?.node_id || e.target_id === node?.node_id
  return (
    <section className={s.card}>
      <div className={s.heading}>
        <h2>
          <GitFork size={17} />
          Call graph
        </h2>
        <span className={s.muted}>
          {nodes.length} {nodes.length === 1 ? 'node' : 'nodes'} · {edges.length}{' '}
          {edges.length === 1 ? 'edge' : 'edges'}
        </span>
      </div>
      <div className={s.graph}>
        {!nodes.length ? (
          <p>No symbols were retrieved.</p>
        ) : (
          <svg width="100%" viewBox={'0 0 330 ' + height} aria-label="Code subgraph">
            <defs>
              {['active', 'quiet'].map(id => (
                <marker
                  key={id}
                  id={id}
                  viewBox="0 0 10 10"
                  refX="9"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path
                    d="M0 0L10 5L0 10Z"
                    fill={id === 'active' ? 'var(--accent)' : 'var(--muted-foreground)'}
                  />
                </marker>
              ))}
            </defs>
            {edges.map((e, i) => {
              const a = positions.get(e.source_id),
                b = positions.get(e.target_id)
              if (a === undefined || b === undefined) return null
              const active = connected(e),
                direct = b === a + 1
              const stroke = active ? 'var(--accent)' : 'var(--muted-foreground)'
              const from = b > a ? 55 : 275,
                lane = b > a ? 15 + (i % 4) * 7 : 315 - (i % 4) * 7
              return (
                <g key={i} fill={stroke}>
                  <title>
                    {e.kind} · {e.confidence}
                  </title>
                  <path
                    fill="none"
                    stroke={stroke}
                    strokeWidth={active ? 2 : 1.4}
                    markerEnd={active ? 'url(#active)' : 'url(#quiet)'}
                    d={
                      direct
                        ? `M165 ${y(a) + 32} V${y(b) - 33}`
                        : `M${from} ${y(a) - 12} H${lane} V${y(b) + 12} H${from}`
                    }
                  />
                  {direct && (
                    <>
                      <rect
                        x="59"
                        y={y(a) + 61}
                        width="212"
                        height="24"
                        rx="12"
                        fill="var(--paper)"
                        stroke={stroke}
                        strokeOpacity=".4"
                      />
                      <text
                        x="165"
                        y={y(a) + 77}
                        textAnchor="middle"
                        fontSize="11"
                        fontWeight="600"
                      >
                        {e.kind} · {Number((e.confidence * 100).toFixed(2))}%
                      </text>
                    </>
                  )}
                </g>
              )
            })}
            {nodes.map((n, i) => {
              const selected = n === node
              return (
                <g
                  key={n.node_id}
                  role="button"
                  tabIndex={0}
                  aria-pressed={selected}
                  aria-label={'Select ' + n.symbol}
                  transform={'translate(55 ' + (y(i) - 32) + ')'}
                  onClick={() => select(n)}
                  onKeyDown={e => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      select(n)
                    }
                  }}
                >
                  <title>
                    {n.symbol} · {location(n)}
                  </title>
                  <rect
                    width="220"
                    height="64"
                    rx="10"
                    fill={selected ? 'var(--tint)' : 'var(--paper)'}
                    stroke={selected ? 'var(--accent)' : 'var(--rule)'}
                    strokeWidth="1.6"
                  />
                  <text x="15" y="27" fill="var(--accent)" fontFamily="monospace" fontSize="15">
                    ƒ
                  </text>
                  <text x="36" y="26" fill="var(--ink)" fontWeight="600" fontSize="14">
                    {short(n.symbol)}
                  </text>
                  <text x="36" y="46" fill="var(--quiet)" fontSize="12">
                    {short(n.file_path)}
                  </text>
                </g>
              )
            })}
          </svg>
        )}
      </div>
      {node && (
        <div className={s.source}>
          <small>Selected symbol</small>
          <strong>{node.symbol}</strong>
          <code>{location(node)}</code>
          {edges.filter(connected).map((e, i) => (
            <code key={i}>
              {nodes[positions.get(e.source_id)!]?.symbol} →{' '}
              {nodes[positions.get(e.target_id)!]?.symbol} · {e.kind} ·{' '}
              {Number((e.confidence * 100).toFixed(2))}%
            </code>
          ))}
        </div>
      )}
    </section>
  )
}

function Detail({ trace }: { trace: TraceRecord }) {
  const [node, select] = useState(trace.graph.nodes[0])
  return (
    <>
      <Graph trace={trace} node={node} select={select} />
      <section className={s.card} aria-label="Trace details">
        <div className={s.detail}>
          <div className={s.between}>
            <code>{trace.trace_id}</code>
            <strong className={trace.passed ? s.green : s.red}>Score {trace.sample_score}</strong>
          </div>
          <div className={s.badges}>
            <b className={s.blue}>{trace.route_type}</b>
            {trace.escalated && <b className={s.amber}>escalated</b>}
            <b className={s.tag}>{trace.executor}</b>
          </div>
          <small>Query</small>
          <strong>{trace.query}</strong>
          <small>Answer</small>
          <p>{trace.answer}</p>
          <h2>
            <ScanSearch size={16} />
            Citation verification
          </h2>
          {!trace.citations.length && <p className={s.muted}>No citations in this trace.</p>}
          {trace.citations.map((c, i) => {
            const match =
              node &&
              c.repo_id === trace.repo_id &&
              c.commit_sha === trace.commit_sha &&
              c.file_path === node.file_path &&
              c.start_line <= node.end_line &&
              c.end_line >= node.start_line
            return (
              <div key={i} data-highlighted={!!match} className={s.citation}>
                <code>
                  <FileCode2 size={14} />
                  {location(c)} · {c.symbol}
                </code>
                <div className={s.badges}>
                  {(['path_exists', 'lines_valid', 'symbol_hit'] as const).map(k => {
                    const Icon = c[k] ? CheckCircle2 : CircleX
                    return (
                      <b key={k} className={c[k] ? s.green : s.red}>
                        <Icon aria-label={c[k] ? 'verified' : 'failed'} size={12} />
                        {k}
                      </b>
                    )
                  })}
                </div>
                <pre>{c.excerpt}</pre>
              </div>
            )
          })}
          <h2>
            <ReceiptText size={16} />
            Step breakdown
          </h2>
        </div>
        <div className={s.tableWrap}>
          <table className={s.usage}>
            <thead>
              <tr>
                <th>Step</th>
                <th>Tokens in / out</th>
                <th>Cost</th>
                <th>Latency</th>
              </tr>
            </thead>
            <tbody>
              {trace.usage.map((u, i) => (
                <tr key={i}>
                  <td>{u.step}</td>
                  <td>
                    {u.prompt_tokens} / {u.completion_tokens}
                  </td>
                  <td>{money(u.cost_usd)}</td>
                  <td>{u.latency_ms} ms</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}

export default function Traces({
  mode,
  repo,
  preview,
  traceId,
  holdout,
}: ViewProps & { traceId: string; holdout: boolean }) {
  const [category, setCategory] = useState('')
  const [route, setRoute] = useState('')
  const [executor, setExecutor] = useState('')
  const [result, setResult] = useState('')
  const [id, setId] = useState(traceId)
  const report = useReport('traces', mode, {
    repo_id: repo,
    category,
    route_type: route,
    executor,
    passed: result ? String(result === 'Pass') : '',
  })
  return (
    <>
      {!(report.value && 'status' in report.value) && (
        <div className={s.filters}>
          <ListFilter size={16} />
          <Filter
            label="All categories"
            value={category}
            onChange={setCategory}
            options={['C1', 'C2', 'C3', 'C4']}
          />
          <Filter
            label="All routes"
            value={route}
            onChange={setRoute}
            options={['FAST_SINGLE_HOP', 'DEEP_MULTI_HOP', 'CONFLICT_AUDIT', 'OUT_OF_SCOPE']}
          />
          <Filter
            label="All executors"
            value={executor}
            onChange={setExecutor}
            options={['deepseek_api', 'codex_cli', 'dsh']}
          />
          <Filter
            label="All results"
            value={result}
            onChange={setResult}
            options={['Pass', 'Fail']}
          />
        </div>
      )}
      <ReportView resource={report} preview={preview}>
        {rows => {
          const selected = rows.find(t => t.trace_id === id)
          if (
            traceId &&
            traceId === id &&
            !selected &&
            !(category || route || executor || result)
          ) {
            return (
              <div className={s.empty}>
                The linked trace is unavailable.
                <button className={s.button} onClick={() => setId('')}>
                  View all traces
                </button>
              </div>
            )
          }
          const current = selected ?? rows[0]
          if (!current)
            return (
              <div className={s.empty}>
                {holdout
                  ? 'Holdout is aggregate-only. Choose a Dev repository to inspect traces.'
                  : 'No matching traces. Try a different filter.'}
              </div>
            )
          return (
            <div className={s.traces}>
              <section className={s.card}>
                <div className={s.heading}>
                  <h2>
                    <Waypoints size={17} />
                    Traces
                  </h2>
                  <b className={s.tag}>{rows.length}</b>
                </div>
                <div className={s.traceList}>
                  {rows.map(t => {
                    const Icon = t.passed ? CheckCircle2 : CircleX
                    return (
                      <button
                        key={t.trace_id}
                        aria-pressed={t === current}
                        onClick={() => setId(t.trace_id)}
                      >
                        <div className={s.between}>
                          <code>
                            <Icon color={t.passed ? 'var(--green)' : 'var(--red)'} size={15} />
                            {t.trace_id}
                          </code>
                          <span>{t.category}</span>
                        </div>
                        <strong>{t.query}</strong>
                        <span>
                          {t.repo_id} · {t.baseline}
                        </span>
                      </button>
                    )
                  })}
                </div>
              </section>
              <Detail key={current.trace_id} trace={current} />
            </div>
          )
        }}
      </ReportView>
    </>
  )
}
