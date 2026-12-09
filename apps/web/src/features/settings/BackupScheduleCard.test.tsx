import { getBackupSchedule, saveBackupSchedule, type BackupSchedule } from '@wherehouse/api-client'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import { BackupScheduleCard } from './BackupScheduleCard'

vi.mock('@wherehouse/api-client', () => ({ getBackupSchedule: vi.fn(), saveBackupSchedule: vi.fn() }))

const off: BackupSchedule = {
  frequency: 'off', time: '02:00', timeZone: 'UTC', weekday: 6, destinations: ['local'],
  retentionCount: 7,
  nextRunAt: null, lastRunAt: null, phase: 'idle', dropboxNeedsApproval: false, results: {},
}

it('saves a daily local schedule with scheduled Dropbox uploads off by default', async () => {
  const user = userEvent.setup()
  vi.mocked(getBackupSchedule).mockResolvedValue(off)
  vi.mocked(saveBackupSchedule).mockResolvedValue({
    ...off, frequency: 'daily', retentionCount: 3, nextRunAt: '2026-12-07T02:00:00Z',
  })
  render(<BackupScheduleCard token="owner-session" dropboxConnected />)
  const frequency = await screen.findByRole('combobox', { name: 'Frequency' })
  expect(frequency).toHaveTextContent('Off')
  await user.click(frequency)
  await user.click(await screen.findByRole('option', { name: 'Daily' }))
  expect(screen.getByRole('checkbox', { name: 'Local storage' })).toBeChecked()
  expect(screen.getByRole('checkbox', { name: 'Dropbox' })).not.toBeChecked()
  const retention = screen.getByLabelText('Scheduled backups to keep per destination')
  expect(retention).toHaveValue(7)
  await user.clear(retention)
  await user.type(retention, '3')
  await user.click(screen.getByRole('button', { name: 'Save schedule' }))
  expect(saveBackupSchedule).toHaveBeenCalledWith('owner-session', expect.objectContaining({
    frequency: 'daily', time: '02:00', destinations: ['local'], retentionCount: 3,
  }))
  expect(await screen.findByText('Next run')).toBeInTheDocument()
  expect(screen.getByText('Schedule saved')).toHaveAttribute('role', 'status')
})

it('groups weekly controls and shows the saved run in its local time zone', async () => {
  vi.mocked(getBackupSchedule).mockResolvedValue({
    ...off,
    frequency: 'weekly',
    timeZone: 'America/Los_Angeles',
    nextRunAt: '2026-12-07T10:00:00Z',
  })
  render(<BackupScheduleCard token="owner-session" dropboxConnected={false} />)

  const card = await screen.findByRole('region', { name: 'Backup schedule' })
  expect(screen.getByRole('combobox', { name: 'Day' })).toHaveTextContent('Sunday')
  expect(screen.getByLabelText('Time')).toHaveValue('02:00')
  expect(screen.getByRole('group', { name: 'Destinations' })).toContainElement(
    screen.getByRole('checkbox', { name: 'Local storage' }),
  )
  expect(screen.getByRole('checkbox', { name: 'Dropbox' })).toBeDisabled()
  expect(screen.getByText('Pacific Time')).toBeInTheDocument()
  expect(card.querySelector('time')).toHaveAttribute('datetime', '2026-12-07T10:00:00Z')
  expect(card.querySelector('time')).toHaveTextContent('2:00 AM PST')
})
