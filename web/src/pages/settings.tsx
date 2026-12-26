import { ArrowDown, ArrowUp } from 'lucide-react'
import { useState } from 'react'
import { Panel, ToolButton } from '@/components/panel'
import { Button } from '@/components/ui/button'
import type { ExportColumn, ExportSettings } from '@/lib/api'
import { inputClass } from '@/lib/layout'
import { useExportSettings, useResetExportSettings, useSaveExportSettings } from '@/lib/queries'
import { cn } from '@/lib/utils'

const COLUMN_INFO: Record<ExportColumn['key'], string> = {
  timestamp: 'Date and time of the weighing',
  date: 'Production date (night shift: the day it started)',
  time: 'Time of the weighing',
  shift: 'Shift',
  lower_limit: 'Lo limit of the product',
  weight: 'Measured weight',
  upper_limit: 'Hi limit of the product',
  target: 'Target weight of the product',
  status: 'Pass or fail',
  judgement: "Indicator's judgement: OK, HI, LO, TD, MD…",
  giveaway: 'Giveaway: (weight − target) ÷ target',
  operator_1: 'Operator 1 (same text on every row)',
  operator_2: 'Operator 2 (same text on every row)',
  sku_name: 'SKU name from the Products page',
  line_sku: 'Line SKU from the Products page',
  product: 'Product name',
  machine: 'Checkweigher code',
  seq: 'Running number on the indicator',
}

const TEXTS = [
  ['pass_text', 'Status of a passed pack', true],
  ['fail_text', 'Status of a rejected pack', true],
  ['operator_1', 'Operator 1 on every row', false],
  ['operator_2', 'Operator 2 on every row', false],
] as const

const SWITCHES = [
  ['blank_margin', 'Leave the first row and column empty'],
  ['summary_sheet', 'Add the Summary sheet with the KPIs'],
] as const

export function SettingsPage() {
  const { data, error } = useExportSettings()
  const save = useSaveExportSettings()
  const reset = useResetExportSettings()
  const [draft, setDraft] = useState<ExportSettings>()
  const settings = draft ?? data
  const busy = save.isPending || reset.isPending
  const problem = error ?? save.error ?? reset.error

  if (!settings) return <p className="text-xs text-muted-foreground">{problem ? problem.message : 'Loading…'}</p>

  const change = (patch: Partial<ExportSettings>) => {
    save.reset()
    setDraft({ ...settings, ...patch })
  }
  const columns = settings.columns ?? []
  const changeColumn = (i: number, patch: Partial<ExportColumn>) =>
    change({ columns: columns.map((c, j) => (j === i ? { ...c, ...patch } : c)) })
  const move = (i: number, by: 1 | -1) => {
    const next = [...columns]
    ;[next[i], next[i + by]] = [next[i + by], next[i]]
    change({ columns: next })
  }

  return (
    <form
      className="grid grid-cols-1 items-start gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]"
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate(settings, { onSuccess: () => setDraft(undefined) })
      }}
    >
      <Panel title="Excel export columns" subtitle="Ticked columns are exported, in this order" bodyClassName="px-0 pb-1">
        <ul className="divide-y divide-border border-t border-border">
          {columns.map((c, i) => (
            <li key={c.key} className="flex items-center gap-3 px-4 py-1.5">
              <label className="flex min-w-0 flex-1 items-center gap-3 text-xs">
                <input
                  type="checkbox"
                  checked={c.show}
                  onChange={(e) => changeColumn(i, { show: e.target.checked })}
                  className="size-4 shrink-0 accent-primary"
                />
                <span className={cn('min-w-0', !c.show && 'text-muted-foreground')}>{COLUMN_INFO[c.key]}</span>
              </label>
              <input
                aria-label={`Header: ${COLUMN_INFO[c.key]}`}
                required
                maxLength={80}
                value={c.header}
                onChange={(e) => changeColumn(i, { header: e.target.value })}
                className={cn(inputClass, 'w-36 shrink-0 sm:w-56', !c.show && 'text-muted-foreground')}
              />
              <span className="flex shrink-0">
                <ToolButton label={`Move ${c.header} up`} disabled={i === 0} onClick={() => move(i, -1)}>
                  <ArrowUp />
                </ToolButton>
                <ToolButton label={`Move ${c.header} down`} disabled={i === columns.length - 1} onClick={() => move(i, 1)}>
                  <ArrowDown />
                </ToolButton>
              </span>
            </li>
          ))}
        </ul>
      </Panel>
      <Panel title="Excel export contents" subtitle="Used for every export, on all PCs">
        <div className="flex flex-col gap-3">
          {TEXTS.map(([key, label, required]) => (
            <label key={key} className="flex flex-col gap-1 text-[11px] text-muted-foreground">
              {label}
              {!required && ' · optional'}
              <input
                required={required}
                maxLength={80}
                value={settings[key]}
                onChange={(e) => change({ [key]: e.target.value })}
                className={cn(inputClass, 'text-foreground')}
              />
            </label>
          ))}
          {SWITCHES.map(([key, label]) => (
            <label key={key} className="flex items-center gap-3 text-xs">
              <input
                type="checkbox"
                checked={settings[key]}
                onChange={(e) => change({ [key]: e.target.checked })}
                className="size-4 shrink-0 accent-primary"
              />
              {label}
            </label>
          ))}
          {problem && <p className="text-xs text-reject">{problem.message}</p>}
          {save.isSuccess && !draft && <p className="text-xs text-ok">Saved. The next export uses these settings.</p>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={!draft || busy} className="press h-9 px-4">
              Save changes
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              className="press h-9 px-4"
              onClick={() => {
                if (!window.confirm('Go back to the default export layout? Your changes are lost.')) return
                save.reset()
                reset.mutate(undefined, { onSuccess: () => setDraft(undefined) })
              }}
            >
              Reset to default
            </Button>
          </div>
        </div>
      </Panel>
    </form>
  )
}
