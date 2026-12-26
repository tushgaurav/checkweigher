import { useState } from 'react'
import { Link, useLocation } from 'react-router'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import type { MachineStatus } from '@/lib/api'
import { fmtG, fmtIndicatorNo } from '@/lib/format'
import { useProducts, useSelectProduct } from '@/lib/queries'

const NONE = 'none'

/** Running product of a machine whose target / limits are not readable; stamped on every new weighing.
 * Follows the product number selected on the indicator, or is picked here when that number is not available. */
export function RunningProduct({ machineId, status: s }: { machineId: number; status: MachineStatus | undefined }) {
  const location = useLocation()
  if (s?.indicator_product_no == null) return <ProductPicker machineId={machineId} selected={s?.selected_product_id} />
  const number = fmtIndicatorNo(s.indicator_group_no, s.indicator_product_no)
  return (
    <div className="flex min-h-9 items-center justify-between gap-2 border border-input px-2.5 py-1.5 text-xs">
      {s.selected_product_id != null && s.product?.name ? (
        <>
          <span className="min-w-0 truncate font-semibold" title={s.product.name}>
            {s.product.name}
          </span>
          <span className="num shrink-0 text-muted-foreground" title="Selected on the indicator">
            {fmtG(s.product.target_g)} · {number}
          </span>
        </>
      ) : (
        <>
          <span className="num font-semibold">Product {number}</span>
          <Link
            to={{ pathname: '/products', search: location.search }}
            state={{ group: s.indicator_group_no, no: s.indicator_product_no }}
            className="shrink-0 font-medium text-primary hover:underline"
          >
            Add name and target
          </Link>
        </>
      )}
    </div>
  )
}

function ProductPicker({ machineId, selected }: { machineId: number; selected: number | null | undefined }) {
  const { data: products } = useProducts()
  const select = useSelectProduct(machineId)
  const location = useLocation()
  // Show the choice until the live status (about 1 Hz) has caught up with it.
  const [chosen, setChosen] = useState<{ id: number | null; replaces: typeof selected }>()
  if (chosen && chosen.replaces !== selected) setChosen(undefined)
  const value = (chosen ? chosen.id : selected) ?? null

  if (products?.length === 0)
    return (
      <Link to={{ pathname: '/products', search: location.search }} className="text-xs font-medium text-primary hover:underline">
        Add products to show their name and EGA
      </Link>
    )
  return (
    <div className="flex flex-col gap-1">
      <Select
        value={value === null ? NONE : String(value)}
        onValueChange={(v) => {
          const id = v === NONE ? null : Number(v)
          setChosen({ id, replaces: selected })
          select.mutate(id, { onError: () => setChosen(undefined) })
        }}
      >
        <SelectTrigger className="h-9 w-full text-xs font-semibold" aria-label="Running product">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={NONE}>No product selected</SelectItem>
          {products?.map((p) => (
            <SelectItem key={p.id} value={String(p.id)}>
              <span>{p.name}</span>
              <span className="num font-normal text-muted-foreground">{fmtG(p.target_g)}</span>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {select.error && <p className="text-[11px] text-reject">{select.error.message}</p>}
    </div>
  )
}
