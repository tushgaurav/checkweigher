import { useState } from 'react'
import { Link, useLocation } from 'react-router'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { fmtG } from '@/lib/format'
import { useProducts, useSelectProduct } from '@/lib/queries'

const NONE = 'none'

/** Running product of a machine whose indicator does not report it; stamped on every new weighing. */
export function ProductPicker({ machineId, selected }: { machineId: number; selected: number | null | undefined }) {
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
