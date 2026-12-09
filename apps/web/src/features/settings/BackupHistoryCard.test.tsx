import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { BackupHistoryCard } from './BackupHistoryCard'

const { getHistory } = vi.hoisted(() => ({ getHistory: vi.fn() }))
vi.mock('@wherehouse/api-client', () => ({ getBackupHistory: getHistory }))

it('loads history only after opening and shows stored archive sizes', async () => {
  getHistory.mockResolvedValue([{
    key: 'wherehouse-20261209T130000Z-01234567.whbackup', stored_at: '2026-12-09T13:00:00Z', size: 1048576,
  }])
  render(<BackupHistoryCard token="owner-session" sources={['local']} />)

  expect(getHistory).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'View stored backups' }))
  expect(await screen.findByText('1 MiB')).toBeInTheDocument()
  expect(getHistory).toHaveBeenCalledWith('owner-session', 'local')
})
