import { File, FileCode2, FileText, Settings2 } from 'lucide-react'
import type { TraceRecord } from '../../../../../../contracts/eval.types'

export function nodeType(path: string) {
  if (/\.(md|mdx|markdown|txt|rst)$/i.test(path)) return { Icon: FileText, label: '文档段落' }
  if (/\.(ya?ml|json|toml|ini)$/i.test(path)) return { Icon: Settings2, label: '配置项' }
  if (/\.(py|tsx?|jsx?|mjs|cjs|go|rs)$/i.test(path)) return { Icon: FileCode2, label: '代码符号' }
  return { Icon: File, label: '文件' }
}

export function traceLabel(t: Pick<TraceRecord, 'trace_id' | 'sample_id' | 'baseline'>) {
  const repeat = t.trace_id.match(/-(\d+)$/)?.[1]
  return [t.sample_id, t.baseline, repeat && '第 ' + repeat + ' 遍'].filter(Boolean).join(' · ')
}

export function stage(id: string) {
  const trial = id.match(/-trial(\d+)-/)
  return trial ? '候选 ' + trial[1] : id.includes('-final-') ? '最终评测' : ''
}

const labels: Record<string, string> = {
  ALL: '全部',
  Dev: '开发集',
  Holdout: '盲测集',
  dev: '开发集',
  holdout: '盲测集',
  FAST_SINGLE_HOP: '单跳直达',
  DEEP_MULTI_HOP: '多跳图搜',
  CONFLICT_AUDIT: '冲突审计',
  OUT_OF_SCOPE: '超出范围',
  DEFINES: '定义',
  EXPORTS: '导出',
  IMPORTS: '导入依赖',
  INHERITS: '继承',
  DIRECT_CALLS: '直接调用',
  DOC_MENTIONS: '文档提及',
  REGISTRY_EVENT_LINK: '事件注册',
  Pass: '通过',
  Fail: '未通过',
  PENDING: '待处理',
  RUNNING: '运行中',
  INDEXED: '已建索引',
  DONE: '已完成',
  QUARANTINED: '已隔离',
  PROMOTED: '已晋升',
  REJECTED_OVERFIT: '过拟合拦截',
  REJECTED_GUARDRAIL: '未通过门控',
  path_exists: '路径存在',
  lines_valid: '行号有效',
  symbol_hit: '符号命中',
  deepseek_api: 'DeepSeek API',
  codex_cli: 'Codex CLI',
  dsh: 'DeepSeek Harness',
}

export const labelOf = (key: string) => labels[key] ?? key
export const score = (value: number) => value.toFixed(4)
export const seconds = (ms: number) => (ms / 1000).toFixed(2) + ' s'
export const money = (value: number) => {
  if (value > 0 && value < 0.00001) return '< $0.00001'
  return (
    '$' +
    value.toLocaleString('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: value < 0.01 ? 5 : 4,
    })
  )
}
