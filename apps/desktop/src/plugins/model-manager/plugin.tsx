/**
 * model-manager — 统一模型与角色面板（随客户端编译的内置插件）。
 *
 * 页面路由 /model-manager（侧边栏 Models + ⌘K 命令）。
 * 数据来自 Python 插件 `/api/plugins/model-manager/{overview,assign}`：
 * 按模态分类各 provider 模型（chat/vision/reasoning/image/embedding/tts/stt/…），
 * 查看并分配 main、auxiliary、tts、stt、image_gen 等角色（写回 config.yaml）。
 */

import {
  Button,
  cn,
  haptic,
  type HermesPlugin,
  host,
  type PaletteContribution,
  PALETTE_AREA,
  type RouteContribution,
  ROUTES_AREA,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Separator,
  type SidebarNavContribution,
  SIDEBAR_NAV_AREA,
  useMutation,
  useQuery,
  useQueryClient
} from '@hermes/plugin-sdk'
import { type PointerEvent as ReactPointerEvent, useEffect, useMemo, useRef, useState } from 'react'

const QK = ['model-manager', 'overview'] as const
const LEFT_MIN = 220
const LEFT_MAX = 560
const LEFT_DEFAULT = 320

const KIND_ORDER = ['all', 'chat', 'vision', 'reasoning', 'image', 'video', 'audio', 'embedding', 'rerank', 'tts', 'stt', 'ocr', 'moderation', 'search'] as const
const KIND_LABEL: Record<string, string> = {
  all: '全部',
  chat: 'Chat',
  vision: 'Vision',
  reasoning: 'Reasoning',
  image: 'Image',
  video: 'Video',
  embedding: 'Embedding',
  rerank: 'Rerank',
  tts: 'TTS',
  stt: 'STT',
  ocr: 'OCR',
  audio: 'Audio',
  moderation: 'Moderation',
  search: 'Search',
  computer: 'Computer'
}
const GROUP_TITLE: Record<string, string> = { main: '主模型', auxiliary: '辅助 Auxiliary', media: '语音 / 图像' }

interface ModelRow {
  provider: string
  provider_name: string
  model: string
  kinds: string[]
  primary_kind: string
  kind_label: string
  capabilities: { context_window?: number | null; max_output?: number | null; reasoning?: boolean; fast?: boolean }
  pricing: { input?: string | null; output?: string | null; cache?: string | null; free?: boolean } | null
}

interface RoleRow {
  id: string
  group: string
  label: string
  assignable: boolean
  kind: 'model' | 'service'
  provider?: string
  model?: string
  value?: string
  note?: string
  providers?: string[]
}

interface Overview {
  generated_at: number
  config_path: string
  current: { provider: string; model: string }
  providers: { slug: string; name: string; count: number; is_current: boolean }[]
  models: ModelRow[]
  roles: RoleRow[]
  role_providers: Record<string, string[]>
}

interface AssignBody {
  role: string
  provider: string
  model: string
}

// ctx.rest is only reachable inside register(); components call through this.
let REST: (path: string, opts?: unknown) => Promise<unknown> = () => Promise.reject(new Error('plugin not registered'))

function ctxText(caps: ModelRow['capabilities'] | undefined): string {
  const c = caps?.context_window
  if (!c) {
    return '-'
  }
  return c >= 1000 ? `${Math.round(c / 1000)}k` : String(c)
}

function Tags({ kinds }: { kinds: string[] }) {
  return (
    <span className="inline-flex flex-wrap gap-1">
      {(kinds || []).map(k => (
        <span
          className="rounded border border-(--ui-stroke-secondary) px-1 py-[1px] text-[0.625rem] leading-none text-(--ui-text-secondary)"
          key={k}
        >
          {KIND_LABEL[k] || k}
        </span>
      ))}
    </span>
  )
}

function ServiceRoleEditor({
  busy,
  onSave,
  providers,
  role
}: {
  busy: boolean
  onSave: (role: string, provider: string, model: string) => void
  providers: string[] | undefined
  role: RoleRow
}) {
  const [provider, setProvider] = useState(role.provider || '')
  const [model, setModel] = useState(role.model || '')
  const opts = (providers && providers.length ? providers : [role.provider || '']).filter(Boolean)
  return (
    <div className="flex flex-wrap items-center gap-1 pl-2">
      <Select onValueChange={setProvider} value={provider}>
        <SelectTrigger className="h-6 rounded rounded-md px-1 text-[0.6875rem]">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {opts.map(p => (
            <SelectItem key={p} value={p}>
              {p}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <input
        className="h-6 w-44 rounded border border-(--ui-stroke-secondary) bg-transparent px-1 text-[0.6875rem]"
        onChange={e => setModel(e.target.value)}
        placeholder="model / voice"
        value={model}
      />
      <button
        className="h-6 rounded px-2 text-[0.6875rem] text-(--ui-accent) hover:bg-(--chrome-action-hover)"
        disabled={busy}
        onClick={() => onSave(role.id, provider, model)}
        type="button"
      >
        保存
      </button>
    </div>
  )
}

function RoleItem({
  busy,
  onSave,
  role,
  roleProviders,
  selected,
  setTarget
}: {
  busy: boolean
  onSave: (role: string, provider: string, model: string) => void
  role: RoleRow
  roleProviders: Record<string, string[]>
  selected: boolean
  setTarget: (id: string) => void
}) {
  const selectable = role.kind === 'model' && role.assignable
  const value = role.value || role.note || '-'
  return (
    <div className="flex items-start gap-2 px-2 py-1.5 text-[0.75rem]">
      <button
        className={cn(
          'min-w-0 flex-1 text-left',
          selectable ? (selected ? 'text-(--ui-accent)' : 'text-(--ui-text-primary)') : 'text-(--ui-text-tertiary)'
        )}
        disabled={!selectable}
        onClick={() => selectable && setTarget(role.id)}
        title={selectable ? '点击选中：然后从右侧模型表分配' : ''}
        type="button"
      >
        <div className="flex flex-col">
          <div className="flex items-center gap-1.5">
            <span className="font-medium">{role.label || role.id}</span>
            <span className="text-[0.625rem] text-(--ui-text-quaternary)">{role.id}</span>
          </div>
          <div className="truncate text-[0.6875rem] text-(--ui-text-tertiary)" title={value}>
            {value}
          </div>
        </div>
      </button>
      {role.kind === 'service' && role.assignable && (
        <ServiceRoleEditor
          busy={busy}
          key={role.id}
          onSave={onSave}
          providers={roleProviders[role.id]}
          role={role}
        />
      )}
    </div>
  )
}

function Board() {
  const { data, error, isError, isLoading, refetch } = useQuery({
    queryFn: async () => (await REST('/overview')) as Overview,
    queryKey: QK,
    refetchOnWindowFocus: false,
    staleTime: 30_000
  })
  const qc = useQueryClient()
  const [kind, setKind] = useState<string>('all')
  const [provider, setProvider] = useState<string>('all')
  const [q, setQ] = useState('')
  const [target, setTarget] = useState('main')
  const [leftWidth, setLeftWidth] = useState<number>(() => {
    try {
      const saved = Number(window.localStorage.getItem('model-manager.leftWidth'))
      if (Number.isFinite(saved) && saved > 0) {
        return Math.min(LEFT_MAX, Math.max(LEFT_MIN, saved))
      }
    } catch {
      /* localStorage can be unavailable */
    }
    return LEFT_DEFAULT
  })
  const dragRef = useRef<{ x: number; w: number } | null>(null)
  useEffect(() => {
    try {
      window.localStorage.setItem('model-manager.leftWidth', String(leftWidth))
    } catch {
      /* ignore */
    }
  }, [leftWidth])

  const assign = useMutation({
    mutationFn: async (body: AssignBody) => (await REST('/assign', { body, method: 'POST' })) as { ok?: boolean },
    onSuccess: (res, body) => {
      haptic('tap')
      const label = body.role + ' → ' + body.provider + (body.model ? '/' + body.model : '')
      host.notify({ kind: 'info', message: `已分配 ${label}` })
      void qc.invalidateQueries({ queryKey: QK })
    },
    onError: err => {
      host.notify({ kind: 'error', message: `分配失败: ${err instanceof Error ? err.message : String(err)}` })
    }
  })

  const roles = data?.roles || []
  const providers = data?.providers || []
  const models = data?.models || []

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return models.filter(m => {
      if (provider !== 'all' && m.provider !== provider) {
        return false
      }
      if (kind !== 'all' && !(m.kinds || []).includes(kind)) {
        return false
      }
      if (needle && !m.model.toLowerCase().includes(needle) && !m.provider.toLowerCase().includes(needle)) {
        return false
      }
      return true
    })
  }, [models, provider, kind, q])

  if (isLoading) {
    return <div className="p-4 text-(--ui-text-tertiary)">读取模型目录…</div>
  }
  if (isError) {
    return (
      <div className="p-4 text-(--ui-danger,var(--ui-text-secondary))">
        读取失败：{error instanceof Error ? error.message : '未知错误'}
      </div>
    )
  }

  const targetRole = roles.find(r => r.id === target)
  const startResize = (e: ReactPointerEvent<HTMLDivElement>) => {
    e.preventDefault()
    dragRef.current = { x: e.clientX, w: leftWidth }
    e.currentTarget.setPointerCapture?.(e.pointerId)
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
  }
  const onResizeMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    if (!drag) {
      return
    }
    setLeftWidth(Math.min(LEFT_MAX, Math.max(LEFT_MIN, drag.w + e.clientX - drag.x)))
  }
  const endResize = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!dragRef.current) {
      return
    }
    dragRef.current = null
    e.currentTarget.releasePointerCapture?.(e.pointerId)
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
  }
  const statusOf = (m: ModelRow, r: string) => {
    const role = roles.find(x => x.id === r)
    if (!role) {
      return false
    }
    const p = role.provider || ''
    const mm = role.model || ''
    return (p === m.provider && mm === m.model) || mm === m.model
  }

  return (
    <div className="flex h-full flex-col overflow-hidden text-sm" data-slot="model-manager-page">
      <div className="flex items-center gap-2 px-3 py-2">
        <div className="font-medium">模型与角色</div>
        <span className="text-[0.6875rem] text-(--ui-text-quaternary)">
          {providers.length} providers · {models.length} models
        </span>
        <div className="flex-1" />
        <Button onClick={() => void refetch()} size="sm" variant="ghost">
          刷新
        </Button>
      </div>
      <Separator />
      <div className="m-0 flex min-h-0 flex-1">
        <div className="min-w-0 shrink-0 overflow-y-auto" style={{ width: leftWidth }}>
          {['main', 'auxiliary', 'media'].map(g => {
            const rs = roles.filter(r => r.group === g)
            if (!rs.length) {
              return null
            }
            return (
              <div key={g}>
                <div className="px-2 pb-1 pt-2 text-[0.625rem] uppercase tracking-wide text-(--ui-text-quaternary)">
                  {GROUP_TITLE[g] || g}
                </div>
                {rs.map(r => (
                  <RoleItem
                    busy={assign.isPending}
                    key={r.id}
                    onSave={(role, prov, model) => assign.mutate({ model, provider: prov, role })}
                    role={r}
                    roleProviders={data?.role_providers || {}}
                    selected={target === r.id}
                    setTarget={setTarget}
                  />
                ))}
              </div>
            )
          })}
          {targetRole && (
            <div className="px-2 py-2 text-[0.625rem] text-(--ui-text-quaternary)">
              当前目标角色：{targetRole.id}（在右侧模型表点击“分配”）
            </div>
          )}
        </div>
        <div
          aria-orientation="vertical"
          className="w-1.5 shrink-0 touch-none select-none cursor-col-resize border-x border-(--ui-stroke-secondary) bg-transparent transition-colors hover:bg-(--ui-accent)/20 active:bg-(--ui-accent)/30"
          onDoubleClick={() => setLeftWidth(LEFT_DEFAULT)}
          onPointerCancel={endResize}
          onPointerDown={startResize}
          onPointerMove={onResizeMove}
          onPointerUp={endResize}
          role="separator"
          title="拖动调整左右栏宽度（双击恢复默认）"
        />
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex flex-wrap items-center gap-1.5 border-b border-(--ui-stroke-secondary) px-2 py-1.5">
            {KIND_ORDER.map(k => (
              <button
                className={cn(
                  'h-6 rounded px-2 text-[0.6875rem]',
                  kind === k
                    ? 'bg-(--chrome-action-hover) text-(--ui-accent)'
                    : 'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover)'
                )}
                key={k}
                onClick={() => setKind(k)}
                type="button"
              >
                {KIND_LABEL[k] || k}
              </button>
            ))}
            <Select onValueChange={setProvider} value={provider}>
              <SelectTrigger className="h-6 rounded-md text-[0.6875rem]">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">全部 provider</SelectItem>
                {providers.map(p => (
                  <SelectItem key={p.slug} value={p.slug}>
                    {p.name || p.slug} ({p.count})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <input
              className="h-6 w-40 rounded border border-(--ui-stroke-secondary) bg-transparent px-1.5 text-[0.6875rem]"
              onChange={e => setQ(e.target.value)}
              placeholder="搜索模型…"
              value={q}
            />
            <div className="flex-1" />
            <span className="text-[0.6875rem] text-(--ui-text-quaternary)">{rows.length} 个</span>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            <table className="w-full border-collapse text-[0.75rem]">
              <thead>
                <tr className="text-left text-[0.625rem] uppercase text-(--ui-text-quaternary)">
                  <th className="sticky top-0 bg-inherit px-2 py-1 font-normal" />
                  <th className="sticky top-0 bg-inherit px-2 py-1 font-normal">Provider</th>
                  <th className="sticky top-0 bg-inherit px-2 py-1 font-normal">Model</th>
                  <th className="sticky top-0 bg-inherit px-2 py-1 font-normal">类型</th>
                  <th className="sticky top-0 bg-inherit px-2 py-1 font-normal">ctx</th>
                  <th className="sticky top-0 bg-inherit px-2 py-1 font-normal">价格</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(m => {
                  const active = statusOf(m, target)
                  return (
                    <tr className="hover:bg-(--chrome-action-hover)" key={m.provider + '::' + m.model}>
                      <td className="px-2 py-1">
                        <button
                          className={cn(
                            'rounded px-1.5 py-[2px] text-[0.6875rem]',
                            active
                              ? 'text-(--ui-text-quaternary)'
                              : 'text-(--ui-accent) hover:bg-(--chrome-action-hover)'
                          )}
                          disabled={assign.isPending || active}
                          onClick={() => assign.mutate({ model: m.model, provider: m.provider, role: target })}
                          type="button"
                        >
                          {active ? '已选' : '分配'}
                        </button>
                      </td>
                      <td className="px-2 py-1 text-(--ui-text-tertiary)">{m.provider}</td>
                      <td className="px-2 py-1 font-mono text-[0.6875rem]" title={m.model}>
                        {m.model}
                      </td>
                      <td className="px-2 py-1">
                        <Tags kinds={m.kinds} />
                      </td>
                      <td className="px-2 py-1 tabular-nums text-(--ui-text-secondary)">{ctxText(m.capabilities)}</td>
                      <td className="px-2 py-1 text-[0.6875rem] text-(--ui-text-tertiary)">
                        {m.pricing && m.pricing.input ? `${m.pricing.input} / ${m.pricing.output || '-'}` : '-'}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  )
}

const plugin: HermesPlugin = {
  id: 'model-manager',
  name: 'Models（统一模型面板）',
  description: '按模态浏览各 provider 模型，并分配 main / auxiliary / tts / stt / image_gen 角色',
  defaultEnabled: true,
  register(ctx) {
    REST = (path, opts) => ctx.rest(path, opts as never)

    ctx.registerMany([
      {
        id: 'page',
        area: ROUTES_AREA,
        data: { path: '/model-manager' } satisfies RouteContribution,
        render: () => <Board />
      },
      {
        id: 'nav',
        area: SIDEBAR_NAV_AREA,
        order: 55,
        data: { codicon: 'layers', label: 'Models', path: '/model-manager' } satisfies SidebarNavContribution
      },
      {
        id: 'open',
        area: PALETTE_AREA,
        data: {
          id: 'model-manager.open',
          label: 'Models — 统一模型与角色面板',
          keywords: ['models', 'roles', 'provider', 'tts', 'vision', 'auxiliary'],
          run: () => host.navigate('/model-manager')
        } satisfies PaletteContribution
      }
    ])
  }
}

export default plugin
