import { useState } from 'react'
import { ArrowRight, ChartBarStacked, ChartLine, GitPullRequest, Pin } from 'lucide-react'
import type {
  EvolutionHistory,
  FailureCounts,
  Proposal,
  Round,
} from '../../../../../../contracts/eval.types'
import { ReportView, useReport, type ViewProps } from './reports'
import s from './lab.module.css'

const causes: Record<keyof FailureCounts, [string, string]> = {
  ROUTER_UNDER_TRIGGER: ['Router under-trigger', '#525acb'],
  ROUTER_OVER_TRIGGER: ['Router over-trigger', '#8ea5fd'],
  GRAPH_HOP_MISSING: ['Missing graph hop', '#20a78f'],
  SYMBOL_DISAMBIGUATION_ERR: ['Symbol ambiguity', '#eaa345'],
  CITATION_HALLUCINATION: ['Citation hallucination', '#e26d78'],
  FALSE_ABSTENTION_OR_OVERCONFIDENCE: ['Abstention / confidence', '#b178cc'],
}
const keys = Object.keys(causes) as (keyof FailureCounts)[]
const series = [
  ['dev_mean', 'Dev', 'var(--accent)'],
  ['holdout_mean', 'Holdout', 'var(--green)'],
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
          Composite score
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
          aria-label="Evolution by round"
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
              aria-label={'Round ' + r.round}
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
                Round {r.round}
              </text>
            </g>
          ))}
        </svg>
        {inspect && (
          <div role="tooltip" className={s.tooltip}>
            R{inspect.round} · Dev {inspect.dev_mean} · Holdout {inspect.holdout_mean}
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
          Failure taxonomy
        </h2>
        <span className={s.muted}>{tip || 'Cases by round'}</span>
      </div>
      <div className={s.bars}>
        {rounds.map(r => (
          <button
            key={r.round}
            onClick={() => select(r.round)}
            aria-pressed={active === r.round}
            onMouseLeave={() => setTip('')}
          >
            R{r.round}
            <span>
              {keys.map(k => (
                <i
                  key={k}
                  style={{ background: causes[k][1], width: (100 * r.failures[k]) / max + '%' }}
                  title={k + ' · ' + r.failures[k]}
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
          <span key={k} title={k}>
            <i style={{ background: causes[k][1] }} />
            {causes[k][0]}
          </span>
        ))}
      </div>
    </section>
  )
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
            Candidate proposals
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
                <span>R{p.round}</span>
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
                  {p.status}
                </b>
              </button>
            ))}
          </div>
          <div className={s.diff}>
            <small>Config diff · Round {round ?? '—'}</small>
            {proposal ? (
              <pre>
                {proposal.config_diff.split('\n').map((line, i) => (
                  <span
                    key={i}
                    className={line.startsWith('+') ? s.add : line.startsWith('-') ? s.remove : ''}
                  >
                    {line}
                  </span>
                ))}
              </pre>
            ) : (
              <p>No proposal this round.</p>
            )}
          </div>
        </div>
      </section>
      <h2 className={s.pinned}>
        <Pin size={16} />
        Pinned failures
      </h2>
      <div className={s.stories}>
        {data.cases.map(c => (
          <article className={s.card} key={c.trace_id}>
            <b className={s.violet} title={c.cause}>
              {causes[c.cause][0]}
            </b>
            <p>
              <span>Action</span>
              {c.action}
            </p>
            <p>
              <span>Rerun</span>
              {c.rerun_result}
            </p>
            <button onClick={() => inspect(c.trace_id)}>
              Inspect Trace <ArrowRight size={14} />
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
