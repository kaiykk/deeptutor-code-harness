'use client'

import { useRef, useState } from 'react'
import { useSearchParams } from 'next/navigation'
import { FeatureCrumb } from '@/components/layout/LocationCrumbs'
import { useShelfFeature } from '@/components/sidebar/PageBar'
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
import { labelOf, ReportView, useReport, type BatchSummary, type Mode } from './reports'
import Overview from './Overview'
import Traces from './Traces'
import Evolution from './Evolution'
import Batch from './Batch'
import s from './lab.module.css'

const tabs = [
  ['Overview', ChartNoAxesCombined, '总览与帕累托'],
  ['Traces', Network, '轨迹与引用检验'],
  ['Evolution', GitBranch, '自进化与失例复盘'],
  ['Batch', Boxes, '批处理监控'],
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
        <span>{repo || '全部仓库'}</span>
        <ChevronDown size={15} />
      </button>
      {open && (
        <div className={s.menu} role="group" aria-label="切换仓库">
          <small>仓库范围</small>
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
              <span>{repo_id || '全部仓库'}</span>
              {split && <b className={split === 'dev' ? s.blue : s.violet}>{labelOf(split)}</b>}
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
  const feature = useShelfFeature('/eval-lab')
  const title = '评测与轨迹实验室'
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
    <div className={s.lab} lang="zh-CN">
      <title>{title}</title>
      {mode === 'preview' && (
        <div className={s.banner}>
          <TriangleAlert size={16} />
          契约预览 · 仅展示契约样例，非真实评测数据
        </div>
      )}
      <div className={s.labHeader}>
        {feature ? (
          <FeatureCrumb
            page={{ ...feature.page, label: title }}
            section={{
              ...feature.section,
              pages: feature.section.pages.map(p =>
                p.href === feature.page.href ? { ...p, label: title } : p
              ),
            }}
          />
        ) : (
          <strong>{title}</strong>
        )}
        <div className={s.runtime}>
          {mode === 'real' && batch.value && 'repos' in batch.value && (
            <div className={s.backend} aria-label="评测配置">
              <span>模型：DeepSeek API (deepseek-flash)</span>
              <span>索引：本地 MiniLM-384</span>
            </div>
          )}
          <div className={s.segments} role="group" aria-label="数据模式">
            <button aria-pressed={mode === 'real'} onClick={() => switchMode('real')}>
              <Database size={13} />
              真实数据
            </button>
            <button aria-pressed={mode === 'preview'} onClick={preview}>
              <FlaskConical size={14} />
              契约预览
            </button>
          </div>
        </div>
      </div>
      <div className={s.nav}>
        <div role="tablist" aria-label="评测与轨迹实验室">
          {tabs.map(([label, Icon, title]) => (
            <button
              key={label}
              role="tab"
              aria-selected={tab === label}
              onClick={() => navigate(label)}
            >
              <Icon size={16} />
              {title}
            </button>
          ))}
        </div>
      </div>
      <div
        className={s.scroll}
        ref={content}
        role="tabpanel"
        aria-label={tabs.find(t => t[0] === tab)?.[2]}
      >
        <div className={s.inner}>
          <div className={s.title}>
            <h1>{tabs.find(t => t[0] === tab)?.[2]}</h1>
            {tab === 'Evolution' ? (
              <span className={s.muted}>全部仓库 · 运行历史</span>
            ) : batch.error && tab !== 'Batch' ? (
              <button className={s.button} onClick={batch.retry}>
                重新加载仓库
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
