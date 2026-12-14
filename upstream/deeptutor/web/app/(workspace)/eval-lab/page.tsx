'use client'

import { useRef, useState } from 'react'
import { useSearchParams } from 'next/navigation'
import {
  BookCopy,
  Boxes,
  ChartNoAxesCombined,
  Check,
  ChevronDown,
  Database,
  FlaskConical,
  GitBranch,
  Network,
  TriangleAlert,
} from 'lucide-react'
import { ReportView, useReport, type BatchSummary, type Mode } from './reports'
import Overview from './Overview'
import Traces from './Traces'
import Evolution from './Evolution'
import Batch from './Batch'
import s from './lab.module.css'

const tabs = [
  ['Overview', ChartNoAxesCombined, 'Ablation & Pareto'],
  ['Traces', Network, 'Trace inspector'],
  ['Evolution', GitBranch, 'Evolution & failure review'],
  ['Batch', Boxes, 'Batch monitor'],
] as const

function Repositories({
  repos,
  repo,
  choose,
}: {
  repos: BatchSummary['repos']
  repo: string
  choose: (id: string) => void
}) {
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  return (
    <div
      className={s.switcher}
      onBlur={e => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false)
      }}
      onKeyDown={e => {
        if (e.key === 'Escape') {
          setOpen(false)
          trigger.current?.focus()
        }
      }}
    >
      <button
        className={s.button}
        ref={trigger}
        aria-expanded={open}
        disabled={!repos.length}
        onClick={() => setOpen(!open)}
      >
        <BookCopy size={16} />
        <span>{repo || 'All Repositories'}</span>
        <ChevronDown size={15} />
      </button>
      {open && (
        <div className={s.menu} role="group" aria-label="Repositories">
          <small>Repository scope</small>
          {[{ repo_id: '', split: '' }, ...repos].map(({ repo_id, split }) => (
            <button
              key={repo_id}
              aria-pressed={repo === repo_id}
              onClick={() => {
                choose(repo_id)
                setOpen(false)
                trigger.current?.focus()
              }}
            >
              <span>{repo_id || 'All Repositories'}</span>
              {split && <b className={split === 'dev' ? s.blue : s.violet}>{split}</b>}
              <Check size={15} opacity={repo === repo_id ? 1 : 0} />
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export default function EvalLab() {
  const search = useSearchParams()
  const [tab, setTab] = useState<string>('Overview')
  const mode = search.get('mode') === 'preview' ? 'preview' : 'real'
  return <Workspace key={mode} mode={mode} tab={tab} setTab={setTab} />
}

function Workspace({
  mode,
  tab,
  setTab,
}: {
  mode: Mode
  tab: string
  setTab: (tab: string) => void
}) {
  const batch = useReport('batch', mode)
  const repos = batch.value && 'repos' in batch.value ? batch.value.repos : []
  const [repo, choose] = useState('')
  const [traceId, setTraceId] = useState('')
  const content = useRef<HTMLDivElement>(null)
  function navigate(to: string, id = '') {
    setTraceId(id)
    setTab(to)
    content.current?.scrollTo(0, 0)
  }
  function switchMode(next: Mode) {
    const url = new URL(window.location.href)
    if (url.searchParams.get('mode') === next) return
    url.searchParams.set('mode', next)
    window.history.pushState(null, '', url)
  }
  const preview = () => switchMode('preview')
  const scope = repos.find(r => r.repo_id === repo)
  const props = { repo, mode, preview }
  return (
    <div className={s.lab}>
      {mode === 'preview' && (
        <div className={s.banner}>
          <TriangleAlert size={16} />
          CONTRACT PREVIEW · SCHEMA SAMPLE — NOT REAL BENCHMARK DATA
        </div>
      )}
      <div className={s.nav}>
        <div role="tablist" aria-label="Lab views">
          {tabs.map(([label, Icon]) => (
            <button
              key={label}
              role="tab"
              aria-selected={tab === label}
              onClick={() => navigate(label)}
            >
              <Icon size={16} />
              {label}
            </button>
          ))}
        </div>
        <div className={s.segments} role="group" aria-label="Data mode">
          <button aria-pressed={mode === 'real'} onClick={() => switchMode('real')}>
            <Database size={13} />
            REAL DATA
          </button>
          <button aria-pressed={mode === 'preview'} onClick={preview}>
            <FlaskConical size={14} />
            CONTRACT PREVIEW
          </button>
        </div>
      </div>
      <div className={s.scroll} ref={content} role="tabpanel" aria-label={tab}>
        <div className={s.inner}>
          <div className={s.title}>
            <h1>{tabs.find(t => t[0] === tab)?.[2]}</h1>
            {tab === 'Evolution' ? (
              <span className={s.muted}>All repositories · Run history</span>
            ) : batch.error && tab !== 'Batch' ? (
              <button className={s.button} onClick={batch.retry}>
                Retry repositories
              </button>
            ) : (
              <Repositories
                repos={repos}
                repo={repo}
                choose={id => {
                  choose(id)
                  setTraceId('')
                }}
              />
            )}
          </div>
          {tab === 'Overview' && <Overview {...props} key={repo} initialSplit={scope?.split} />}
          {tab === 'Traces' && (
            <Traces {...props} key={repo} traceId={traceId} holdout={scope?.split === 'holdout'} />
          )}
          {tab === 'Evolution' && (
            <Evolution
              {...props}
              inspect={id => {
                choose('')
                navigate('Traces', id)
              }}
            />
          )}
          {tab === 'Batch' && (
            <ReportView resource={batch} preview={preview}>
              {data => <Batch key={repo} data={data} repo={repo} />}
            </ReportView>
          )}
        </div>
      </div>
    </div>
  )
}
