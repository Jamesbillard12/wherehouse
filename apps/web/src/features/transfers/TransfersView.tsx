import { closeTransfer, listTransfers, type InventoryTransfer, type TransferStatus } from '@wherehouse/api-client'
import { ArrowRight, ArrowRightLeft, Plus } from 'lucide-react'
import { useEffect, useState } from 'react'

import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/wherehouse/ConfirmDialog'
import { PageHeader } from '@/components/wherehouse/PageHeader'
import { EmptyState, ErrorState, LoadingState } from '@/components/wherehouse/StateDisplay'
import type { OverviewInventory } from '@/features/dashboard/useOverviewInventory'
import { formatDate } from '@/shared/utils/date'
import { message } from '@/shared/utils/errors'
import { TransferEditor, type TransferSeed } from './TransferEditor'

const statuses = [
  { id: 'pending', label: 'Pending' },
  { id: 'completed', label: 'Completed' },
  { id: 'cancelled', label: 'Cancelled' },
] as const
const pageSize = 25

function entryLabel(entry: InventoryTransfer['contents'][number]) {
  const quantity = entry.quantity ? ` · ${Number(entry.quantity)}${entry.unit ? ` ${entry.unit}` : ''}` : ''
  return `${entry.name} · ${entry.code}${quantity}`
}

export function TransfersView({ inventory, onChanged, onSeedConsumed, refreshKey, seed, token, workspaceId }: {
  inventory: OverviewInventory
  onChanged: () => void
  onSeedConsumed: () => void
  refreshKey: number
  seed?: TransferSeed
  token: string
  workspaceId: string
}) {
  const [status, setStatus] = useState<TransferStatus>('pending')
  const [page, setPage] = useState(0)
  const [transfers, setTransfers] = useState<InventoryTransfer[]>()
  const [listError, setListError] = useState<string | null>(null)
  const [editor, setEditor] = useState<{ transfer?: InventoryTransfer; seed?: TransferSeed } | null>(seed ? { seed } : null)
  const [decision, setDecision] = useState<{ transfer: InventoryTransfer; action: 'complete' | 'cancel' }>()
  const [closing, setClosing] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [retry, setRetry] = useState(0)
  const hasTwoLocations = inventory.areas.length + inventory.zones.length
    + inventory.containers.filter(container => !container.is_archived).length >= 2

  useEffect(() => {
    if (seed) onSeedConsumed()
  }, [seed, onSeedConsumed])

  useEffect(() => {
    let active = true
    setListError(null)
    void listTransfers(token, workspaceId, status, page * pageSize, pageSize + 1).then(
      result => { if (active) setTransfers(result) },
      reason => { if (active) setListError(message(reason)) },
    )
    return () => { active = false }
  }, [token, workspaceId, status, refreshKey, retry, page])

  function changeStatus(nextStatus: TransferStatus) {
    if (status !== nextStatus || page !== 0) setTransfers(undefined)
    setStatus(nextStatus)
    setPage(0)
  }

  async function confirm() {
    if (!decision || closing) return
    const { transfer, action } = decision
    setClosing(true)
    setActionError(null)
    try {
      const closed = await closeTransfer(token, workspaceId, transfer.id, action, transfer.revision)
      setDecision(undefined)
      changeStatus(closed.status)
      onChanged()
    } catch (reason) {
      setActionError(message(reason))
      setRetry(value => value + 1)
    } finally {
      setClosing(false)
    }
  }

  return (
    <section className="mx-auto grid max-w-[1100px] gap-5">
      <PageHeader title="Transfers" description="Move items and containers together and review past moves."
        actions={<Button disabled={inventory.loading || !!inventory.error || !hasTwoLocations}
          onClick={() => setEditor({})}><Plus aria-hidden="true" /> New transfer</Button>} />
      <nav aria-label="Transfer status" className="flex flex-wrap gap-2">
        {statuses.map(option => <Button key={option.id} variant={status === option.id ? 'default' : 'outline'}
          aria-pressed={status === option.id} onClick={() => changeStatus(option.id)}>{option.label}</Button>)}
      </nav>
      {listError ? <ErrorState title="Unable to load transfers" description={listError}
        action={<Button variant="outline" onClick={() => setRetry(value => value + 1)}>Retry</Button>} />
        : !transfers ? <LoadingState label="Loading transfers…" />
        : transfers.length === 0 ? <EmptyState icon={ArrowRightLeft} title={`No ${status} transfers`}
          description={status === 'pending'
            ? hasTwoLocations ? 'Create a transfer to prepare a move.' : 'Add a second location before creating a transfer.'
            : undefined} />
        : <div className="grid gap-3">
          {transfers.slice(0, pageSize).map(transfer => (
            <article className="settings-card" key={transfer.id}>
              <h2 className="flex flex-wrap items-center gap-2 text-base font-semibold">{transfer.source.label}
                <ArrowRight aria-label="to" role="img" className="size-4" />{transfer.destination.label}</h2>
              <p className="muted text-sm">
                {transfer.contents.length} selected · Created by {transfer.created_by.name} · {formatDate(transfer.created_at)}
              </p>
              {transfer.closed_by && <p className="text-sm">
                {transfer.status === 'completed' ? 'Completed' : 'Cancelled'} by {transfer.closed_by.name} · {formatDate(transfer.completed_at ?? transfer.cancelled_at)}
              </p>}
              <details>
                <summary className="cursor-pointer font-medium">Transfer details</summary>
                {transfer.notes && <p className="mt-2 whitespace-pre-wrap">{transfer.notes}</p>}
                <ul className="mt-2 grid gap-2 text-sm">
                  {transfer.contents.map(entry => <li key={`${entry.kind}:${entry.id}`}>{entryLabel(entry)}</li>)}
                  {transfer.carried_contents.map(entry => <li key={`${entry.kind}:${entry.id}`}>
                    {entryLabel(entry)} <span className="muted">{entry.source_label} → {entry.destination_label}</span>
                  </li>)}
                </ul>
                {transfer.contents.length === 0 && <p className="muted">No inventory selected.</p>}
              </details>
              {transfer.status === 'pending' && <div className="flex flex-wrap gap-2">
                <Button disabled={inventory.loading || !!inventory.error} variant="outline" onClick={() => setEditor({ transfer })}>Edit transfer</Button>
                <Button disabled={!transfer.contents.length} onClick={() => {
                  setActionError(null)
                  setDecision({ transfer, action: 'complete' })
                }}>Complete transfer</Button>
                <Button variant="ghost" onClick={() => {
                  setActionError(null)
                  setDecision({ transfer, action: 'cancel' })
                }}>Cancel transfer</Button>
              </div>}
            </article>
          ))}
        </div>}
      {(page > 0 || (transfers?.length ?? 0) > pageSize) && <nav aria-label="Transfer pages" className="flex gap-2">
        <Button disabled={page === 0} variant="outline" onClick={() => { setTransfers(undefined); setPage(page - 1) }}>Previous</Button>
        <Button disabled={(transfers?.length ?? 0) <= pageSize} variant="outline"
          onClick={() => { setTransfers(undefined); setPage(page + 1) }}>Next</Button>
      </nav>}
      {editor && <TransferEditor inventory={inventory} onClose={() => setEditor(null)}
        onSaved={() => { setEditor(null); changeStatus('pending'); onChanged() }}
        seed={editor.seed} token={token} transfer={editor.transfer} workspaceId={workspaceId} />}
      <ConfirmDialog open={!!decision} busy={closing} error={actionError} onCancel={() => setDecision(undefined)}
        onConfirm={confirm} destructive={decision?.action === 'cancel'}
        title={decision?.action === 'complete' ? 'Complete this transfer?' : 'Cancel this transfer?'}
        confirmLabel={decision?.action === 'complete' ? 'Complete transfer' : 'Cancel transfer'}
        cancelLabel="Go back" description={decision?.action === 'complete'
          ? 'The selected inventory will move to the destination together.'
          : 'The transfer will be recorded as cancelled. Inventory will stay at its current location.'} />
    </section>
  )
}
