import type { ApplianceStorageStatus } from '@wherehouse/api-client'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import { ExternalDriveSetup } from './ExternalDriveSetup'

const drive = {
  id: 'usb-id', model: 'USB SSD', vendor: null, capacityBytes: 100_000_000_000,
  connection: 'usb', filesystem: 'ext4', filesystemUuid: 'usb-filesystem',
  mountPoints: [], usage: null, primary: false, selectable: true, unselectableReason: null,
}
const storage: ApplianceStorageStatus = {
  schemaVersion: 1, primary: 'internal', filesystemUuid: null, phase: 'healthy',
  message: 'Internal storage is ready', devices: [drive], mountPoint: null, usage: null,
  nas: { enabled: false, available: false, share: 'Shared', username: null, server: '', address: '' },
}
const setup = { busy: false, error: null, refresh: vi.fn(), start: vi.fn() }

it('confirms erasure for the selected drive before starting setup', async () => {
  const start = vi.fn()
  const user = userEvent.setup()
  render(<ExternalDriveSetup canManage setup={{ ...setup, status: storage, start }} />)

  await user.click(screen.getByRole('button', { name: 'Set up drive' }))
  const dialog = within(screen.getByRole('alertdialog'))
  const confirm = dialog.getByRole('button', { name: 'Erase and set up drive' })
  expect(confirm).toBeDisabled()
  await user.type(dialog.getByRole('textbox'), 'ERASE AND USE THIS DRIVE')
  await user.click(confirm)
  expect(start).toHaveBeenCalledWith(drive, 'ERASE AND USE THIS DRIVE')
})

it('offers to use an already prepared drive without asking to erase it again', async () => {
  const start = vi.fn()
  const status = { ...storage, phase: 'prepared' as const, device: { id: drive.id }, filesystemUuid: drive.filesystemUuid }
  render(<ExternalDriveSetup canManage setup={{ ...setup, status, start }} />)
  await userEvent.click(screen.getByRole('button', { name: 'Use prepared drive' }))
  expect(start).toHaveBeenCalledWith(drive)
  expect(screen.queryByRole('alertdialog')).toBeNull()
})
