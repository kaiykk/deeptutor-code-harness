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
import {
  Filter,
  labelOf,
  money,
  score,
  seconds,
  ReportView,
  useReport,
  type TraceRecord,
  type ViewProps,
} from './reports'
import s from './lab.module.css'
import { nodeType, traceLabel, stage } from './presentation'

const location = (n: GraphNode | TraceRecord['citations'][number]) =>
  n.file_path + ':' + n.start_line + '-' + n.end_line
function short(text: string) {
  let size = 0
  let result = ''
  for (const char of text) {
    size += char.charCodeAt(0) > 255 ? 2 : 1
    if (size > 21) return result + '…'
    result += char
  }
  return result
}

function stepLabel(step: string) {
  const [name, tool] = step.split(' ')
  const names: Record<string, string> = {
    route: '意图路由',
    hybrid: '混合检索',
    expand: '图谱扩展',
    expand_query: '查询扩展',
    'expand_query:invalid_plan': '扩展计划无效',
    verify: '引用校验',
    native_chat: '原生问答',
    'abstain:insufficient_evidence': '证据不足，拒答',
    retrieve: '检索',
    answer: '回答',
    grep_symbol: 'L3 符号检索',
    read_file_range: 'L3 片段精读',
  }
  return names[name === 'L3' ? tool : name] ?? labelOf(step)
}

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
  const gap = edges.length ? 148 : 100
  const height = Math.max(270, nodes.length * gap)
  const y = (i: number) => height / 2 + (i - (nodes.length - 1) / 2) * gap
  const connected = (e: (typeof edges)[number]) =>
    e.source_id === node?.node_id || e.target_id === node?.node_id
  return (
    <section className={s.card}>
      <div className={s.heading}>
        <h2>
          <GitFork size={17} />
          {edges.length ? '代码调用与依赖子图' : '召回锚点（单跳直达 · 无调用边）'}
        </h2>
        <span className={s.muted}>
          {nodes.length} 个节点 · {edges.length} 条边
        </span>
      </div>
      {!edges.length && (
        <p className={s.graphNote}>本次轨迹未记录调用边。选择锚点可定位右侧引用。</p>
      )}
      <div className={s.graph}>
        {!nodes.length ? (
          <p>此轨迹没有召回节点。</p>
        ) : (
          <svg width="100%" viewBox={'0 0 330 ' + height} aria-label="代码与文档子图">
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
                    {labelOf(e.kind)} · 置信度 {(e.confidence * 100).toFixed(0)}%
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
                        {labelOf(e.kind)} · 置信度 {Number((e.confidence * 100).toFixed(2))}%
                      </text>
                    </>
                  )}
                </g>
              )
            })}
            {nodes.map((n, i) => {
              const selected = n === node
              const { Icon, label } = nodeType(n.file_path)
              return (
                <g
                  key={n.node_id}
                  role="button"
                  tabIndex={0}
                  aria-pressed={selected}
                  aria-label={'选择' + label + ' ' + n.symbol}
                  data-type={label}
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
                    {label} · {n.symbol} · {location(n)}
                  </title>
                  <rect
                    width="220"
                    height="64"
                    rx="10"
                    fill={selected ? 'var(--tint)' : 'var(--paper)'}
                    stroke={selected ? 'var(--accent)' : 'var(--rule)'}
                    strokeWidth="1.6"
                  />
                  <Icon x="12" y="8" size={15} color="var(--accent)" />
                  <text x="35" y="19" fontSize="11" fill="var(--accent)">
                    {label}
                  </text>
                  <text x="35" y="37" fill="var(--ink)" fontWeight="600" fontSize="14">
                    {short(n.symbol)}
                  </text>
                  <text x="35" y="53" fill="var(--quiet)" fontSize="12">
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
          <small>已选{nodeType(node.file_path).label}</small>
          <strong>{node.symbol}</strong>
          <code>{location(node)}</code>
          {edges.filter(connected).map((e, i) => (
            <code key={i}>
              {nodes[positions.get(e.source_id)!]?.symbol} →{' '}
              {nodes[positions.get(e.target_id)!]?.symbol} · {labelOf(e.kind)} · 置信度{' '}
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
      <section className={`${s.card} ${s.inspector}`} aria-label="轨迹详情">
        <div className={s.detail}>
          <div className={s.between}>
            <code className={s.traceId}>{trace.trace_id}</code>
            <strong className={trace.passed ? s.green : s.red}>
              {trace.passed ? '通过' : '未通过'} · 主分 {score(trace.sample_score)}
            </strong>
          </div>
          <div className={s.badges}>
            <b className={s.blue}>{labelOf(trace.route_type)}</b>
            {trace.escalated && <b className={s.amber}>已升级</b>}
            <b className={s.tag}>{labelOf(trace.executor)}</b>
          </div>
          <small>问题</small>
          <strong>{trace.query}</strong>
          <small>回答</small>
          <p>{trace.answer}</p>
          <h2>
            <ScanSearch size={16} />
            引用检验
          </h2>
          {!trace.citations.length && <p className={s.muted}>此轨迹没有引用。</p>}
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
                        <Icon aria-label={c[k] ? '通过' : '失败'} size={12} />
                        {labelOf(k)}
                      </b>
                    )
                  })}
                </div>
                <pre tabIndex={0}>{c.excerpt}</pre>
              </div>
            )
          })}
          <h2>
            <ReceiptText size={16} />
            步骤明细
          </h2>
        </div>
        <div className={s.tableWrap}>
          <table className={s.usage}>
            <thead>
              <tr>
                <th>步骤</th>
                <th>输入 / 输出词元</th>
                <th>成本</th>
                <th>延迟</th>
              </tr>
            </thead>
            <tbody>
              {trace.usage.map((u, i) => (
                <tr key={i}>
                  <td title={u.step}>{stepLabel(u.step)}</td>
                  <td>
                    {u.prompt_tokens} / {u.completion_tokens}
                  </td>
                  <td>{money(u.cost_usd)}</td>
                  <td>{seconds(u.latency_ms)}</td>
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
            label="全部题型"
            value={category}
            onChange={setCategory}
            options={['C1', 'C2', 'C3', 'C4']}
          />
          <Filter
            label="全部路由"
            value={route}
            onChange={setRoute}
            options={['FAST_SINGLE_HOP', 'DEEP_MULTI_HOP', 'CONFLICT_AUDIT', 'OUT_OF_SCOPE']}
          />
          <Filter
            label="全部执行器"
            value={executor}
            onChange={setExecutor}
            options={['deepseek_api', 'codex_cli', 'dsh']}
          />
          <Filter label="全部结果" value={result} onChange={setResult} options={['Pass', 'Fail']} />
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
                关联轨迹不可用。
                <button className={s.button} onClick={() => setId('')}>
                  查看全部轨迹
                </button>
              </div>
            )
          }
          const current = selected ?? rows[0]
          if (!current)
            return (
              <div className={s.empty}>
                {holdout
                  ? '盲测集仅显示汇总指标。请选择开发集仓库查看轨迹。'
                  : '没有匹配的轨迹，请更换筛选条件。'}
              </div>
            )
          return (
            <div className={s.traces}>
              <section className={s.card}>
                <div className={s.heading}>
                  <h2>
                    <Waypoints size={17} />
                    轨迹列表
                  </h2>
                  <b className={s.tag}>{rows.length}</b>
                </div>
                <div className={s.traceList}>
                  {rows.map(t => {
                    const Icon = t.passed ? CheckCircle2 : CircleX
                    return (
                      <button
                        key={t.trace_id}
                        data-trace={t.trace_id}
                        aria-pressed={t === current}
                        onClick={() => setId(t.trace_id)}
                      >
                        <div className={s.between}>
                          <code>
                            <Icon color={t.passed ? 'var(--green)' : 'var(--red)'} size={15} />
                            {traceLabel(t)}
                          </code>
                        </div>
                        <strong>{t.query}</strong>
                        <span>
                          {labelOf(t.route_type)} · {score(t.sample_score)}{' '}
                          {stage(t.trace_id) && ' · ' + stage(t.trace_id)}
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
