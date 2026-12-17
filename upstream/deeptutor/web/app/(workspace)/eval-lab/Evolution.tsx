import { useState } from 'react'
import { ArrowRight, ChartBarStacked, ChartLine, GitPullRequest, Pin } from 'lucide-react'
import type {
  EvolutionHistory,
  FailureCounts,
  Proposal,
  Round,
} from '../../../../../../contracts/eval.types'
import { labelOf, score, ReportView, useReport, type ViewProps } from './reports'
import s from './lab.module.css'

const causes: Record<keyof FailureCounts, [string, string]> = {
  ROUTER_UNDER_TRIGGER: ['路由升级不足', '#525acb'],
  ROUTER_OVER_TRIGGER: ['路由过度升级', '#8ea5fd'],
  GRAPH_HOP_MISSING: ['图谱漏跳', '#20a78f'],
  SYMBOL_DISAMBIGUATION_ERR: ['符号消歧错误', '#eaa345'],
  CITATION_HALLUCINATION: ['引用幻觉', '#e26d78'],
  FALSE_ABSTENTION_OR_OVERCONFIDENCE: ['误拒答或过度自信', '#b178cc'],
}
const keys = Object.keys(causes) as (keyof FailureCounts)[]
const series = [
  ['dev_mean', '开发集', 'var(--accent)'],
  ['holdout_mean', '盲测集', 'var(--green)'],
] as const
type SelectRound = { rounds: Round[]; select: (round: number) => void; active?: number }

function Trend({ rounds, select, active }: SelectRound) {
  const [inspect, setInspect] = useState<Round>()
  const values = rounds.flatMap(r => [r.dev_mean, r.holdout_mean])
  const low = Math.max(0, Math.min(...values) - 0.05),
    high = Math.min(1, Math.max(...values) + 0.05)
  const y = (v: number) => 10 + (106 * (high - v)) / (high - low)
  const width = Math.max(430, rounds.length * 86)
  const x = (i: number) =>
    rounds.length === 1 ? width / 2 : 68 + ((width - 118) * i) / (rounds.length - 1)
  return (
    <section className={s.card}>
      <div className={s.heading}>
        <h2>
          <ChartLine size={17} />
          综合主分趋势
        </h2>
        <div className={s.legend}>
          {series.map(([key, name, color]) => (
            <span key={key}>
              <i style={{ background: color }} />
              {name}
            </span>
          ))}
        </div>
      </div>
      <div className={s.trend}>
        <svg
          viewBox={'0 0 ' + width + ' 152'}
          style={{ minWidth: rounds.length * 86 }}
          aria-label="各轮评测主分"
        >
          {[0, 1, 2].map(i => (
            <g key={i}>
              <path
                d={`M41 ${10 + 53 * i} H${width - 14}`}
                stroke="var(--rule)"
                strokeDasharray="4 3"
              />
              <text x="4" y={14 + 53 * i}>
                {(high - (i * (high - low)) / 2).toFixed(2)}
              </text>
            </g>
          ))}
          {series.map(([k, , color]) => (
            <polyline
              key={k}
              points={rounds.map((r, i) => [x(i), y(r[k])].join(',')).join(' ')}
              fill="none"
              stroke={color}
              strokeWidth="2.3"
            />
          ))}
          {rounds.map((r, i) => (
            <g
              key={r.round}
              role="button"
              tabIndex={0}
              aria-label={'第 ' + r.round + ' 轮'}
              onMouseEnter={() => setInspect(r)}
              onMouseLeave={() => setInspect(undefined)}
              onFocus={() => setInspect(r)}
              onBlur={() => setInspect(undefined)}
              onClick={() => select(r.round)}
              onKeyDown={e => {
                if (e.key === 'Enter') select(r.round)
              }}
            >
              <rect
                x={x(i) - 35}
                y="3"
                width="70"
                height="144"
                rx="6"
                fill={active === r.round ? 'var(--accent)' : 'transparent'}
                opacity=".06"
              />
              {series.map(([k, , color]) => (
                <circle
                  key={k}
                  cx={x(i)}
                  cy={y(r[k])}
                  r="5"
                  fill={color}
                  stroke="var(--paper)"
                  strokeWidth="2"
                />
              ))}
              <text x={x(i)} y="139" textAnchor="middle">
                第 {r.round} 轮
              </text>
            </g>
          ))}
        </svg>
        {inspect && (
          <div role="tooltip" className={s.tooltip}>
            第 {inspect.round} 轮 · 开发集 {score(inspect.dev_mean)} · 盲测集{' '}
            {score(inspect.holdout_mean)}
          </div>
        )}
      </div>
    </section>
  )
}

function Taxonomy({ rounds, select, active }: SelectRound) {
  const total = (r: Round) => Object.values(r.failures).reduce((a, b) => a + b, 0)
  const max = Math.max(1, ...rounds.map(total))
  const [tip, setTip] = useState('')
  return (
    <section className={s.card}>
      <div className={s.heading}>
        <h2>
          <ChartBarStacked size={17} />
          失例归因
        </h2>
        <span className={s.muted}>{tip || '每轮失例数'}</span>
      </div>
      <div className={s.bars}>
        {rounds.map(r => (
          <button
            key={r.round}
            onClick={() => select(r.round)}
            aria-pressed={active === r.round}
            onMouseLeave={() => setTip('')}
          >
            第 {r.round} 轮
            <span>
              {keys.map(k => (
                <i
                  key={k}
                  style={{ background: causes[k][1], width: (100 * r.failures[k]) / max + '%' }}
                  title={causes[k][0] + ' · ' + r.failures[k]}
                  onMouseEnter={() => setTip(causes[k][0] + ' · ' + r.failures[k])}
                />
              ))}
            </span>
            {total(r)}
          </button>
        ))}
      </div>
      <div className={s.key}>
        {keys.map(k => (
          <span key={k} title={causes[k][0]}>
            <i style={{ background: causes[k][1] }} />
            {causes[k][0]}
          </span>
        ))}
      </div>
    </section>
  )
}

function actionText(text: string) {
  const actions: Record<string, string> = {
    'Search a second scope before deciding evidence sufficiency.':
      '扩大检索范围，再判断证据是否充分。',
    'Check unique exact symbol matches before graph expansion.':
      '扩展图谱前，先检查是否精确命中唯一符号。',
    'Follow cross-file registration edges within the hop budget.':
      '在跳数限制内追踪跨文件注册关系。',
    'Escalate uncertain single-hop answers before drafting.': '单跳证据不足时，先深搜再生成回答。',
    'Resolve exports and prefer implementation over conflicting prose.':
      '解析导出关系，文档与实现冲突时以实现为准。',
    'Recheck every claimed span and omit unsupported claims.':
      '复查引用行区间，删除缺少依据的结论。',
  }
  return actions[text] ?? text
}

function changes(raw: string): string[] {
  // Historical records may contain a line diff or a structured policy pair.
  try {
    const { before, after, cause } = JSON.parse(raw)
    const keys = Array.from(new Set([...Object.keys(before), ...Object.keys(after)]))
    const format = (value: unknown) =>
      Array.isArray(value)
        ? value.map(actionText).join('；') || '无'
        : (JSON.stringify(value) ?? '无')
    const names: Record<string, string> = {
      fast_min_confidence: '单跳置信度下限',
      graph_hops: '图谱跳数',
      prefer_exact_symbol: '优先精确符号',
      evidence_threshold: '证据阈值',
      deep_k: '深搜节点上限',
      max_tool_steps: '工具步数上限',
      sop: '操作指引',
    }
    const lines = keys
      .filter(k => k !== 'version' && JSON.stringify(before[k]) !== JSON.stringify(after[k]))
      .flatMap(k => [
        '- ' + (names[k] ?? k) + '：' + format(before[k]),
        '+ ' + (names[k] ?? k) + '：' + format(after[k]),
      ])
    if (lines.length) return [causes[cause as keyof FailureCounts]?.[0] ?? cause, ...lines]
  } catch {
    // Plain-text patches retain their exact field names and signs.
  }
  return raw.split('\n')
}

function Review({ data, inspect }: { data: EvolutionHistory; inspect: (id: string) => void }) {
  const [proposal, setProposal] = useState<Proposal | undefined>(data.proposals[0])
  const [round, setRound] = useState(proposal?.round)
  function select(n: number) {
    setRound(n)
    setProposal(data.proposals.find(p => p.round === n))
  }
  const chart = { rounds: data.rounds, active: round, select }
  return (
    <>
      <div className={s.charts}>
        <Trend {...chart} />
        <Taxonomy {...chart} />
      </div>
      <section className={s.card}>
        <div className={s.heading}>
          <h2>
            <GitPullRequest size={17} />
            候选策略
          </h2>
          <code className={s.muted}>{data.run_id}</code>
        </div>
        <div className={s.review}>
          <div className={s.proposals}>
            {data.proposals.map(p => (
              <button
                key={p.proposal_id}
                aria-pressed={proposal === p}
                onClick={() => {
                  setProposal(p)
                  setRound(p.round)
                }}
              >
                <span>第 {p.round} 轮</span>
                <code>{p.proposal_id}</code>
                <b
                  className={
                    p.status === 'PROMOTED'
                      ? s.green
                      : p.status === 'REJECTED_OVERFIT'
                        ? s.red
                        : s.amber
                  }
                >
                  {labelOf(p.status)}
                </b>
              </button>
            ))}
          </div>
          <div className={s.diff}>
            <small>策略变更 · 第 {round ?? '—'} 轮</small>
            {proposal ? (
              <>
                <pre>
                  {changes(proposal.config_diff).map((line, i) => (
                    <span
                      key={i}
                      className={
                        line.startsWith('+') ? s.add : line.startsWith('-') ? s.remove : ''
                      }
                    >
                      {line}
                    </span>
                  ))}
                </pre>
                {proposal.config_diff.startsWith('{') && (
                  <details>
                    <summary>查看原始配置</summary>
                    <pre>{proposal.config_diff}</pre>
                  </details>
                )}
              </>
            ) : (
              <p>本轮没有提案。</p>
            )}
          </div>
        </div>
      </section>
      <h2 className={s.pinned}>
        <Pin size={16} />
        重点失例复盘
      </h2>
      <div className={s.stories}>
        {data.cases.map(c => (
          <article className={s.card} key={c.trace_id}>
            <b className={s.violet} title={c.cause}>
              {causes[c.cause][0]}
            </b>
            <p>
              <span>改进措施</span>
              {actionText(c.action)}
            </p>
            <p>
              <span>复测结果</span>
              {c.rerun_result
                .replace(/REJECTED_OVERFIT|REJECTED_GUARDRAIL|PROMOTED/g, labelOf)
                .replace(/\d+\.\d{5,}/g, x => score(Number(x)))}
            </p>
            <button onClick={() => inspect(c.trace_id)}>
              查看轨迹 <ArrowRight size={14} />
            </button>
          </article>
        ))}
      </div>
    </>
  )
}

export default function Evolution({
  mode,
  preview,
  inspect,
}: ViewProps & { inspect: (id: string) => void }) {
  const history = useReport('evolution', mode)
  return (
    <ReportView resource={history} preview={preview}>
      {data => <Review data={data} inspect={inspect} />}
    </ReportView>
  )
}
