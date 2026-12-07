import {
  createTransfer, editTransfer, type InventoryTransfer, type TransferEntry, type TransferLocation,
} from '@wherehouse/api-client'
import { useState, type FormEvent } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { LocationSelector, type LocationSelection } from '@/components/wherehouse/LocationSelector'
import { StatusMessage } from '@/components/wherehouse/StateDisplay'
import type { OverviewInventory } from '@/features/dashboard/useOverviewInventory'
import { message } from '@/shared/utils/errors'

export type TransferSeed = { source: TransferLocation; entry?: TransferEntry }

function createOperationId() {
  // The Pi also serves the app over local HTTP, where randomUUID is unavailable.
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
}

function key(location?: TransferLocation): LocationSelection {
  return location ? `${location.kind}:${location.id}` : ''
}

function locationFromKey(value: LocationSelection): TransferLocation | null {
  if (!value) return null
  const [kind, id] = value.split(':')
  if (!id || (kind !== 'area' && kind !== 'zone' && kind !== 'container')) return null
  return { kind, id }
}

function entriesAt(source: LocationSelection, inventory: OverviewInventory) {
  const containerParents = new Map(inventory.containerPlacements.map(row => [row.container_id, row.parent_container_id]))
  const placements = new Map(inventory.itemPlacements.map(row => [
    row.item_id,
    row.container_id ? `container:${row.container_id}` : row.zone_id ? `zone:${row.zone_id}` : `area:${row.area_id}`,
  ]))
  return [
    ...inventory.items.filter(item => !item.is_archived && placements.get(item.id) === source)
      .map(item => ({ kind: 'item' as const, id: item.id, name: item.name, code: item.code })),
    ...inventory.containers.filter(container => {
      const parent = containerParents.get(container.id)
      const current = parent ? `container:${parent}` : container.zone_id ? `zone:${container.zone_id}` : `area:${container.area_id}`
      return !container.is_archived && container.is_movable && current === source
    }).map(container => ({ kind: 'container' as const, id: container.id, name: container.name, code: container.code })),
  ].sort((left, right) => left.name.localeCompare(right.name))
}

function entryKey(entry: TransferEntry) {
  return `${entry.kind}:${entry.id}`
}

export function TransferEditor({ inventory, onClose, onSaved, seed, token, transfer, workspaceId }: {
  inventory: OverviewInventory
  onClose: () => void
  onSaved: (transfer: InventoryTransfer) => void
  seed?: TransferSeed
  token: string
  transfer?: InventoryTransfer
  workspaceId: string
}) {
  const [source, setSource] = useState(key(transfer?.source ?? seed?.source))
  const [destination, setDestination] = useState(key(transfer?.destination))
  const [entries, setEntries] = useState<TransferEntry[]>(transfer?.contents ?? (seed?.entry ? [seed.entry] : []))
  const [notes, setNotes] = useState(transfer?.notes ?? '')
  const [operationId, setOperationId] = useState(createOperationId)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState('')
  const candidates = entriesAt(source, inventory)
  const eligibleKeys = new Set(candidates.map(entryKey))
  const unavailable = entries.filter(entry => !eligibleKeys.has(entryKey(entry)))
  const visibleEntries = candidates.filter(entry => `${entry.name} ${entry.code}`.toLowerCase().includes(filter.trim().toLowerCase()))
  const selected = new Set(entries.map(entryKey))
  const locations = { ...inventory, containers: inventory.containers.filter(container => !container.is_archived) }

  function changeDraft() {
    setError(null)
    // Retries keep the operation ID until the user changes the request.
    setOperationId(createOperationId())
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const origin = locationFromKey(source)
    const target = locationFromKey(destination)
    if (!origin || !target || source === destination) {
      setError('Choose different source and destination locations.')
      return
    }
    setPending(true)
    setError(null)
    try {
      const draft = { source: origin, destination: target, entries: entries.map(({ kind, id }) => ({ kind, id })), notes }
      const result = transfer
        ? await editTransfer(token, workspaceId, transfer.id, { ...draft, revision: transfer.revision })
        : await createTransfer(token, workspaceId, { ...draft, operation_id: operationId })
      onSaved(result)
    } catch (reason) {
      setError(message(reason))
    } finally {
      setPending(false)
    }
  }

  return (
    <Dialog open onOpenChange={open => { if (!open && !pending) onClose() }}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-xl" showCloseButton={!pending}>
        <DialogHeader>
          <DialogTitle>{transfer ? 'Edit transfer' : 'New transfer'}</DialogTitle>
          <DialogDescription>Inventory stays at its current location until you complete the transfer.</DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={event => void save(event)}>
          <fieldset className="grid gap-4" disabled={pending || inventory.loading || !!inventory.error}>
            <div className="grid gap-3 sm:grid-cols-2">
              <LocationSelector {...locations} label="Source" name="source" required value={source} onChange={event => {
                setSource(event.target.value as LocationSelection)
                setEntries([])
                setFilter('')
                changeDraft()
              }} />
              <LocationSelector {...locations} label="Destination" name="destination" required value={destination} onChange={event => {
                setDestination(event.target.value as LocationSelection)
                changeDraft()
              }} />
            </div>
            <fieldset className="grid gap-2">
              <legend className="font-semibold">Inventory ({entries.length} selected)</legend>
              {source && candidates.length > 8 && <input aria-label="Filter inventory" placeholder="Filter by name or code" value={filter} onChange={event => setFilter(event.target.value)} />}
              <div className="grid max-h-48 gap-2 overflow-y-auto">
                {visibleEntries.map(entry => <label key={entryKey(entry)} className="flex! items-center gap-2">
                  <input className="size-4! shrink-0 p-0! accent-primary" type="checkbox" checked={selected.has(entryKey(entry))}
                    disabled={!selected.has(entryKey(entry)) && entries.length >= 200} onChange={event => {
                      setEntries(current => event.target.checked ? [...current, entry] : current.filter(row => entryKey(row) !== entryKey(entry)))
                      changeDraft()
                    }} />
                  <span>{entry.name} <span className="muted">· {entry.code}</span></span>
                </label>)}
              </div>
              {source && !visibleEntries.length && <p className="muted">{candidates.length ? 'No matching inventory.' : 'No movable inventory directly in this location.'}</p>}
              {unavailable.length > 0 && <StatusMessage tone="warning">
                {unavailable.length} selected entries are no longer at the source.
                {' '}<Button size="sm" variant="outline" onClick={() => {
                  setEntries(current => current.filter(entry => eligibleKeys.has(entryKey(entry))))
                  changeDraft()
                }}>Remove unavailable entries</Button>
              </StatusMessage>}
              {!source && <p className="muted">Choose the source to see its items and containers.</p>}
            </fieldset>
            <label className="grid gap-1">Notes <Textarea maxLength={2000} value={notes} onChange={event => {
              setNotes(event.target.value)
              changeDraft()
            }} /></label>
          </fieldset>
          {error && <StatusMessage tone="error">{error}</StatusMessage>}
          <DialogFooter>
            <DialogClose disabled={pending} render={<Button variant="outline" />}>Cancel</DialogClose>
            <Button type="submit" pending={pending} disabled={inventory.loading || !!inventory.error || !!unavailable.length || !source || !destination}>
              {transfer ? 'Save transfer' : 'Create transfer'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
