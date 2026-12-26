import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useLocation } from 'react-router'
import { Panel, ToolButton } from '@/components/panel'
import { Button } from '@/components/ui/button'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import type { CatalogProduct, ProductInput } from '@/lib/api'
import { fmtG, fmtIndicatorNo } from '@/lib/format'
import { inputClass } from '@/lib/layout'
import { useDeleteProduct, useProducts, useSaveProduct } from '@/lib/queries'
import { cn } from '@/lib/utils'

const WEIGHTS = [
  ['target_g', 'Target'],
  ['lolo_g', 'LoLo limit'],
  ['lo_g', 'Lo limit'],
  ['hi_g', 'Hi limit'],
  ['hihi_g', 'HiHi limit'],
] as const

const SKUS = [
  ['sku_name', 'SKU name'],
  ['line_sku', 'Line SKU'],
] as const

type IndicatorNo = { group: number; no: number }

function ProductForm({ product, number, onDone }: { product?: CatalogProduct; number?: IndicatorNo; onDone: () => void }) {
  const save = useSaveProduct()

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = e.currentTarget
    const values = new FormData(form)
    const text = (key: string) => String(values.get(key) ?? '').trim() || null
    const optional = (key: string) => {
      const v = text(key)
      return v === null ? null : Number(v)
    }
    const body: ProductInput = {
      name: String(values.get('name')),
      sku_name: text('sku_name'),
      line_sku: text('line_sku'),
      target_g: Number(values.get('target_g')),
      lolo_g: optional('lolo_g'),
      lo_g: optional('lo_g'),
      hi_g: optional('hi_g'),
      hihi_g: optional('hihi_g'),
      indicator_group_no: optional('indicator_group_no'),
      indicator_product_no: optional('indicator_product_no'),
    }
    save.mutate(
      { id: product?.id, body },
      {
        onSuccess: () => {
          form.reset()
          onDone()
        },
      },
    )
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <label className="flex flex-col gap-1 text-[11px] text-muted-foreground">
        Name
        <input name="name" required maxLength={80} defaultValue={product?.name} className={cn(inputClass, 'text-foreground')} />
      </label>
      <div className="grid grid-cols-2 gap-3">
        {SKUS.map(([key, label]) => (
          <label key={key} className="flex flex-col gap-1 text-[11px] text-muted-foreground">
            {label} · optional
            <input name={key} maxLength={80} defaultValue={product?.[key] ?? undefined} className={cn(inputClass, 'text-foreground')} />
          </label>
        ))}
        {(
          [
            ['indicator_group_no', 'Group no. on indicator', 10, number?.group],
            ['indicator_product_no', 'Product no. on indicator', 100, number?.no],
          ] as const
        ).map(([key, label, max, preset]) => (
          <label key={key} className="flex flex-col gap-1 text-[11px] text-muted-foreground">
            {label}
            <input
              name={key}
              type="number"
              min="1"
              max={max}
              defaultValue={product ? (product[key] ?? undefined) : preset}
              className={cn(inputClass, 'num text-foreground')}
            />
          </label>
        ))}
        {WEIGHTS.map(([key, label]) => (
          <label key={key} className={cn('flex flex-col gap-1 text-[11px] text-muted-foreground', key === 'target_g' && 'col-span-2')}>
            {label} (g){key !== 'target_g' && ' · optional'}
            <input
              name={key}
              type="number"
              step="any"
              min="0"
              inputMode="decimal"
              required={key === 'target_g'}
              defaultValue={product?.[key] ?? undefined}
              className={cn(inputClass, 'num text-foreground')}
            />
          </label>
        ))}
      </div>
      <p className="text-[11px] text-muted-foreground">
        SKU name and line SKU are printed on each row of the Excel export. Without a SKU name, the product name is used.
      </p>
      <p className="text-[11px] text-muted-foreground">
        With its number (01-002 is group 1, product 2), the product is selected automatically when the indicator runs it.
        Limits are only shown on the charts and in the Excel export. The indicator judges packs with its own limits, so enter the same values here.
      </p>
      {save.error && <p className="text-xs text-reject">{save.error.message}</p>}
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending} className="press h-9 gap-2 px-4">
          {!product && <Plus />}
          {product ? 'Save changes' : 'Add product'}
        </Button>
        {product && (
          <Button type="button" variant="outline" className="press h-9 px-4" onClick={onDone}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  )
}

export function ProductsPage() {
  const { data: products, error } = useProducts()
  const remove = useDeleteProduct()
  const number = useLocation().state as IndicatorNo | null
  const [editing, setEditing] = useState<CatalogProduct | undefined>()
  const problem = error ?? remove.error

  return (
    <div className="grid grid-cols-1 items-start gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
      <Panel
        title={editing ? `Edit ${editing.name}` : 'Add product'}
        subtitle={editing ? 'New target and limits apply to packs weighed from now on' : 'Weights in grams'}
      >
        <ProductForm key={editing?.id ?? 'new'} product={editing} number={number ?? undefined} onDone={() => setEditing(undefined)} />
      </Panel>
      <Panel title="Products" subtitle="Matched to the indicator by number; without one, select the product on the checkweigher's card" bodyClassName="px-0 pb-1">
        {problem && <p className="px-4 pb-2 text-xs text-reject">{problem.message}</p>}
        {products?.length === 0 ? (
          <p className="px-4 pb-3 text-xs text-muted-foreground">No products yet. Add the first one with the form.</p>
        ) : (
          <Table className="text-[12px]">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Name</TableHead>
                {SKUS.map(([key, label]) => (
                  <TableHead key={key}>{label}</TableHead>
                ))}
                <TableHead>No. on indicator</TableHead>
                {WEIGHTS.map(([key, label]) => (
                  <TableHead key={key} className="text-right">
                    {label}
                  </TableHead>
                ))}
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {products?.map((p) => (
                <TableRow key={p.id}>
                  <TableCell className="font-semibold">{p.name}</TableCell>
                  {SKUS.map(([key]) => (
                    <TableCell key={key}>{p[key] ?? '—'}</TableCell>
                  ))}
                  <TableCell className="num">{fmtIndicatorNo(p.indicator_group_no, p.indicator_product_no)}</TableCell>
                  {WEIGHTS.map(([key]) => (
                    <TableCell key={key} className="num text-right">
                      {fmtG(p[key])}
                    </TableCell>
                  ))}
                  <TableCell className="text-right whitespace-nowrap">
                    <ToolButton label={`Edit ${p.name}`} onClick={() => setEditing(p)}>
                      <Pencil />
                    </ToolButton>
                    <ToolButton
                      label={`Remove ${p.name}`}
                      onClick={() => {
                        if (!window.confirm(`Remove ${p.name} from the list? Its past weighings are kept.`)) return
                        remove.mutate(p.id, { onSuccess: () => setEditing((e) => (e?.id === p.id ? undefined : e)) })
                      }}
                    >
                      <Trash2 />
                    </ToolButton>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Panel>
    </div>
  )
}
