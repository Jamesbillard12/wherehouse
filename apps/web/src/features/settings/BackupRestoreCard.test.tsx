import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { BackupRestoreCard } from './BackupRestoreCard'

const { getBackupRestoreStatus, listRestoreBackups, startBackupRestore } = vi.hoisted(() => ({
  getBackupRestoreStatus: vi.fn(), listRestoreBackups: vi.fn(), startBackupRestore: vi.fn(),
}))
vi.mock('@wherehouse/api-client', async original => ({
  ...(await original<typeof import('@wherehouse/api-client')>()),
  getBackupRestoreStatus, listRestoreBackups, startBackupRestore,
}))

const backup = { key: 'wherehouse-20261206T040000Z-abcdef12.whbackup', created_at: '2026-12-06T04:00:00Z', size: 1024 }

describe('BackupRestoreCard', () => {
  beforeEach(() => {
    getBackupRestoreStatus.mockReset().mockResolvedValue({ phase: 'idle', message: null })
    listRestoreBackups.mockReset().mockResolvedValue([backup])
    startBackupRestore.mockReset()
  })

  it('requires backup selection and a matching confirmation before submitting', async () => {
    startBackupRestore.mockResolvedValue({ phase: 'preparing', message: 'Preparing restored data' })
    render(<BackupRestoreCard dropboxConnected token="owner-token" />)
    const choose = screen.getByRole('button', { name: 'Choose a backup' })
    await waitFor(() => expect(choose).toBeEnabled())
    fireEvent.click(choose)
    expect(screen.getByRole('button', { name: 'Review restore' })).toBeDisabled()
    fireEvent.click(await screen.findByRole('combobox', { name: 'Backup' }))
    fireEvent.click(await screen.findByRole('option', { name: /abcdef12/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Review restore' }))
    expect(screen.getByRole('alertdialog', { name: 'Restore this Pi?' })).toBeInTheDocument()
    const confirm = screen.getByRole('button', { name: 'Restore backup' })
    expect(confirm).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Type RESTORE BACKUP to continue'), { target: { value: 'RESTORE BACKUP' } })
    fireEvent.click(confirm)
    await waitFor(() => expect(startBackupRestore).toHaveBeenCalledWith('owner-token', {
      provider: 'local', key: backup.key, confirmation: 'RESTORE BACKUP', operation_id: expect.stringMatching(/^[a-f0-9]{32}$/),
    }))
  })

  it('shows why a destination has no selectable backups', async () => {
    listRestoreBackups.mockResolvedValue([])
    render(<BackupRestoreCard dropboxConnected={false} token="owner-token" />)
    const choose = screen.getByRole('button', { name: 'Choose a backup' })
    await waitFor(() => expect(choose).toBeEnabled())
    fireEvent.click(choose)
    expect(await screen.findByText(/no compatible backups from this Pi/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Review restore' })).toBeDisabled()
    expect(startBackupRestore).not.toHaveBeenCalled()
  })
})
