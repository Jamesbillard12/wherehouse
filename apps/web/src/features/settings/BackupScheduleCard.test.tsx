import { getBackupSchedule, saveBackupSchedule, type BackupSchedule } from '@wherehouse/api-client'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import { BackupScheduleCard } from './BackupScheduleCard'

vi.mock('@wherehouse/api-client', () => ({ getBackupSchedule: vi.fn(), saveBackupSchedule: vi.fn() }))

const off: BackupSchedule = {
  frequency: 'off', time: '02:00', timeZone: 'UTC', weekday: 6, destinations: ['local'],
  nextRunAt: null, lastRunAt: null, phase: 'idle', dropboxNeedsApproval: false, results: {},
}

it('saves a daily local schedule with scheduled Dropbox uploads off by default', async () => {
  const user = userEvent.setup()
  vi.mocked(getBackupSchedule).mockResolvedValue(off)
  vi.mocked(saveBackupSchedule).mockResolvedValue({
    ...off, frequency: 'daily', nextRunAt: '2026-12-07T02:00:00Z',
  })
  render(<BackupScheduleCard token="owner-session" dropboxConnected />)
  const frequency = await screen.findByRole('combobox', { name: 'Frequency' })
  expect(frequency).toHaveTextContent('Off')
  await user.click(frequency)
  await user.click(await screen.findByRole('option', { name: 'Daily' }))
  expect(screen.getByRole('checkbox', { name: 'Local storage' })).toBeChecked()
  expect(screen.getByRole('checkbox', { name: 'Dropbox' })).not.toBeChecked()
  await user.click(screen.getByRole('button', { name: 'Save schedule' }))
  expect(saveBackupSchedule).toHaveBeenCalledWith('owner-session', expect.objectContaining({
    frequency: 'daily', time: '02:00', destinations: ['local'],
  }))
  expect(await screen.findByText(/Next run:/)).toBeInTheDocument()
})
