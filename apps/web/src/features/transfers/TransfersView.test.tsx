import type { InventoryTransfer } from '@wherehouse/api-client'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { OverviewInventory } from '@/features/dashboard/useOverviewInventory'
import { TransfersView } from './TransfersView'

const { listTransfers, createTransfer, closeTransfer } = vi.hoisted(() => ({
  listTransfers: vi.fn(), createTransfer: vi.fn(), closeTransfer: vi.fn(),
}))
vi.mock('@wherehouse/api-client', async original => ({
  ...await original<typeof import('@wherehouse/api-client')>(),
  listTransfers, createTransfer, closeTransfer,
}))

const origin = { kind: 'area' as const, id: 'garage' }
const target = { kind: 'area' as const, id: 'trailer' }
const drill = { kind: 'item' as const, id: 'drill', name: 'Drill', code: 'ITM-001' }
const dates = { created_at: '2026-12-07T00:00:00Z', updated_at: '2026-12-07T00:00:00Z' }
const area = { ...dates, workspace_id: 'home', icon: 'warehouse', description: null }
const inventory: OverviewInventory = {
  areas: [{ ...area, id: origin.id, name: 'Garage' }, { ...area, id: target.id, name: 'Trailer' }],
  items: [{
    ...dates, workspace_id: 'home', id: drill.id, name: drill.name, code: drill.code,
    identifier_type: 'none', description: null, quantity: '1', unit: null, manufacturer: null,
    model: null, serial_number: null, notes: null, image_path: null, is_archived: false,
  }],
  itemPlacements: [{
    ...dates, id: 'placement', item_id: drill.id, area_id: origin.id, zone_id: null,
    container_id: null, relationship_type: null,
  }],
  zones: [], containers: [], containerPlacements: [], loading: false, error: null,
}
const transfer: InventoryTransfer = {
  id: 'transfer', workspace_id: 'home', status: 'pending', revision: 1,
  source: { ...origin, label: 'Garage' }, destination: { ...target, label: 'Trailer' },
  notes: 'Test note', contents: [drill], carried_contents: [],
  created_by: { id: 'owner', name: 'Alex', client: 'user_session' }, closed_by: null,
  created_at: '2026-12-07T00:00:00Z', updated_at: '2026-12-07T00:00:00Z', completed_at: null, cancelled_at: null,
}

describe('TransfersView', () => {
  beforeEach(() => {
    listTransfers.mockReset().mockResolvedValue([transfer])
    createTransfer.mockReset().mockResolvedValue(transfer)
    closeTransfer.mockReset()
  })

  it('creates a pending transfer from a source and selected inventory', async () => {
    const user = userEvent.setup()
    const onChanged = vi.fn()
    render(<TransfersView inventory={inventory} onChanged={onChanged} onSeedConsumed={vi.fn()}
      token="token" workspaceId="home" refreshKey={0} />)
    await user.click(screen.getByRole('button', { name: 'New transfer' }))
    const editor = within(screen.getByRole('dialog', { name: 'New transfer' }))
    await user.selectOptions(editor.getByRole('combobox', { name: 'Source' }), 'area:garage')
    await user.selectOptions(editor.getByRole('combobox', { name: 'Destination' }), 'area:trailer')
    await user.click(editor.getByRole('checkbox', { name: /Drill/ }))
    await user.click(editor.getByRole('button', { name: 'Create transfer' }))

    expect(createTransfer).toHaveBeenCalledWith('token', 'home', {
      source: origin, destination: target, entries: [{ kind: 'item', id: drill.id }],
      notes: '', operation_id: expect.stringMatching(/^[0-9a-f-]{36}$/),
    })
    await waitFor(() => expect(onChanged).toHaveBeenCalledOnce())
  })

  it('requires confirmation and switches to completed history after success', async () => {
    const user = userEvent.setup()
    const completed = { ...transfer, status: 'completed', closed_by: transfer.created_by, completed_at: transfer.created_at }
    closeTransfer.mockResolvedValue(completed)
    listTransfers.mockImplementation((_token, _workspace, status) =>
      Promise.resolve(status === 'completed' ? [completed] : [transfer]))
    render(<TransfersView inventory={inventory} onChanged={vi.fn()} onSeedConsumed={vi.fn()}
      token="token" workspaceId="home" refreshKey={0} />)

    await user.click(await screen.findByRole('button', { name: 'Complete transfer' }))
    expect(closeTransfer).not.toHaveBeenCalled()
    const dialog = within(screen.getByRole('alertdialog', { name: 'Complete this transfer?' }))
    await user.click(dialog.getByRole('button', { name: 'Complete transfer' }))

    expect(closeTransfer).toHaveBeenCalledWith('token', 'home', 'transfer', 'complete', 1)
    expect(await screen.findByText(/Completed by Alex/)).toBeInTheDocument()
  })
})
