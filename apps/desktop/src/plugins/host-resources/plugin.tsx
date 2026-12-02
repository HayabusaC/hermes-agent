/**
 * host-resources — 本机资源状态栏芯片（随客户端编译的内置插件）。
 *
 * 数据全部来自本机 Python 插件 `/api/plugins/host-resources/sensors`
 * （`~/.hermes/plugins/host-resources/dashboard/plugin_api.py`）。读数是这台机器
 * 自己的事（CPU/温度/风扇来自 hwmon 与 EC，GPU 来自 nvidia-smi 或 sysfs），所以
 * 探测被搬进那个插件，核心不再包含 `hermes_cli/host_sensors.py` 与
 * `local_runtime/intel_gpu.py`，也不再在 `/api/local-models/hardware` 里带
 * `host` 字段。
 *
 * 芯片只放一个事实（常驻内存 used/total），其余进下拉面板：和它替换掉的核心
 * 组件 `system-resources-statusbar.tsx` 一样的取舍。
 */

import { cn, type HermesPlugin, STATUSBAR_AREAS, useQuery } from '@hermes/plugin-sdk'

const QK = ['host-resources', 'sensors'] as const

interface SensorsPayload {
  read_at: number
  host: {
    cpu_util_percent?: number | null
    load1?: number | null
    cpu_mhz?: number | null
    cpu_temp_c?: number | null
    fan_rpm?: number | null
    cores?: number | null
    cpu_model?: string | null
    source?: string
  }
  memory: { ram_total_bytes: number | null; ram_available_bytes: number | null }
  gpu: { gpu_name?: string | null; gpu_util_percent?: number | null; gpu_mhz?: number | null; gpu_mhz_max?: number | null }
  budget: {
    uma?: boolean
    vram_total_bytes?: number | null
    vram_usable_bytes?: number | null
    vram_used_bytes?: number | null
    vram_label?: string | null
  }
  errors?: Record<string, string>
}

// ctx.rest is only reachable inside register(); components call through this.
let REST: (path: string, opts?: unknown) => Promise<unknown> = () => Promise.reject(new Error('plugin not registered'))

function gb(bytes: number | null | undefined): string {
  return bytes ? `${(bytes / (1 << 30)).toFixed(0)}G` : '—'
}

function gbLong(bytes: number | null | undefined): string {
  return bytes ? `${(bytes / (1 << 30)).toFixed(1)} GB` : '—'
}

function useSensors() {
  return useQuery({
    queryKey: QK,
    queryFn: async () => (await REST('/sensors')) as SensorsPayload,
    refetchInterval: 5_000,
    staleTime: 2_000
  })
}

function MeterRow({ label, percent, value }: { label: string; percent: number | null; value: string }) {
  return (
    <div className="grid gap-1">
      <div className="flex items-baseline justify-between gap-2">
        {/* Label yields, value never does: a truncated label beats a clipped
            number — "15.2 GB" losing its tail reads as a wrong number. */}
        <span className="truncate text-muted-foreground">{label}</span>
        <span className="shrink-0 whitespace-nowrap tabular-nums text-foreground">{value}</span>
      </div>
      {percent !== null && (
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-(--ui-bg-tertiary)">
          <div
            className="h-full rounded-full bg-primary transition-[width] duration-500"
            style={{ width: `${Math.max(1, Math.min(100, percent))}%` }}
          />
        </div>
      )}
    </div>
  )
}

function Chip() {
  const { data } = useSensors()
  const total = data?.memory.ram_total_bytes ?? null
  const avail = data?.memory.ram_available_bytes ?? null
  const used = total !== null && avail !== null ? total - avail : null

  return (
    <span className={cn('flex items-center gap-1.5 text-[0.6875rem] text-(--ui-text-tertiary)')}>
      {data ? `RAM ${gb(used)}/${gb(total)}` : '资源'}
    </span>
  )
}

function Panel() {
  const { data } = useSensors()

  if (!data) {
    return <div className="p-3 text-[0.75rem] text-(--ui-text-tertiary)">读取中…</div>
  }

  const { host, gpu, budget } = data
  const total = data.memory.ram_total_bytes
  const avail = data.memory.ram_available_bytes
  const used = total !== null && avail !== null ? total - avail : null
  const ramPercent = total && used !== null ? Math.round((used / total) * 100) : null
  const vramUsed = budget.vram_used_bytes ?? null
  const vramTotal = budget.vram_total_bytes ?? null
  const vramPercent = vramUsed !== null && vramTotal ? Math.round((vramUsed / vramTotal) * 100) : null
  const cpuPercent = host.cpu_util_percent ?? null

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3 p-3 text-[0.75rem]" data-slot="host-resources-panel">
      {/* Both names are long marketing strings: each truncates with the full
          text in its tooltip — 16rem fits neither. */}
      <div className="grid min-w-0 gap-0.5">
        <p className="font-medium text-foreground">本机资源</p>
        {host.cpu_model && (
          <p className="min-w-0 truncate text-[0.6875rem] text-muted-foreground" title={host.cpu_model}>
            {host.cpu_model}
          </p>
        )}
        {gpu.gpu_name && (
          <p className="min-w-0 truncate text-[0.6875rem] text-muted-foreground" title={gpu.gpu_name}>
            {gpu.gpu_name}
          </p>
        )}
      </div>

      {/* Dedicated VRAM only: an Intel iGPU shares system RAM and reports no
          per-adapter figure, so the RAM row already tells that story. */}
      {vramUsed !== null && (
        <MeterRow label="GPU 显存" percent={vramPercent} value={`${gbLong(vramUsed)} / ${gbLong(vramTotal)}`} />
      )}

      <MeterRow label="内存" percent={ramPercent} value={`${gbLong(used)} / ${gbLong(total)}`} />

      {cpuPercent !== null && <MeterRow label="CPU" percent={cpuPercent} value={`${Math.round(cpuPercent)}%`} />}

      {host.load1 != null && <MeterRow label="负载" percent={null} value={host.load1.toFixed(2)} />}

      {/* A GPU whose utilization cannot be measured (Intel iGPU without perf
          access) still reports its clock, which is the useful next fact. */}
      {gpu.gpu_mhz != null && (
        <MeterRow
          label="GPU 时钟"
          percent={null}
          value={
            gpu.gpu_mhz_max != null && gpu.gpu_mhz_max !== gpu.gpu_mhz
              ? `${gpu.gpu_mhz} / ${gpu.gpu_mhz_max} MHz`
              : `${gpu.gpu_mhz} MHz`
          }
        />
      )}

      {host.cpu_mhz != null && <MeterRow label="主频" percent={null} value={`${(host.cpu_mhz / 1000).toFixed(2)} GHz`} />}
      {host.cpu_temp_c != null && <MeterRow label="温度" percent={null} value={`${host.cpu_temp_c} °C`} />}
      {host.fan_rpm != null && <MeterRow label="风扇" percent={null} value={`${host.fan_rpm} rpm`} />}

      {budget.uma && <p className="text-[0.6875rem] text-muted-foreground">统一内存：GPU 与 CPU 共享同一块 RAM</p>}
    </div>
  )
}

const plugin: HermesPlugin = {
  id: 'host-resources',
  name: '本机资源（host-resources）',
  description: '状态栏的 CPU / 内存 / 温度 / 风扇 / GPU 读数，数据来自本机 host-resources 插件',
  defaultEnabled: true,
  register(ctx) {
    REST = (path, opts) => ctx.rest(path, opts as never)

    ctx.register({
      id: 'chip',
      area: STATUSBAR_AREAS.right,
      order: 119,
      data: {
        id: 'host-resources-chip',
        variant: 'menu',
        menuAlign: 'end',
        menuClassName: 'w-64 p-0',
        title: '本机资源：内存 / CPU / 温度 / GPU',
        toggleLabel: '本机资源',
        label: <Chip />,
        menuContent: () => <Panel />
      }
    })
  }
}

export default plugin
