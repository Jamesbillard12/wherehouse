import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

const { getPostgresUpdate, checkPostgresUpdate, installPostgresUpdate } = vi.hoisted(() => ({
  getPostgresUpdate: vi.fn(),
  checkPostgresUpdate: vi.fn(),
  installPostgresUpdate: vi.fn(),
}))

vi.mock('@wherehouse/api-client', () => ({ getPostgresUpdate, checkPostgresUpdate, installPostgresUpdate }))

import { PostgresUpdateCard } from './PostgresUpdateCard'

it('confirms the selected PostgreSQL version before requesting installation', async () => {
  getPostgresUpdate.mockResolvedValue({ phase: 'idle', currentVersion: '17.11', message: 'Check for updates.' })
  checkPostgresUpdate.mockResolvedValue({
    phase: 'available', currentVersion: '17.11', availableVersion: '17.12', message: 'Update available.',
  })
  installPostgresUpdate.mockResolvedValue({ phase: 'checking', currentVersion: '17.11', message: 'Checking the release.' })

  render(<PostgresUpdateCard token="token" />)
  expect(await screen.findByText('17.11')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Check for updates' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Install PostgreSQL 17.12' }))
  expect(screen.getByRole('alertdialog', { name: 'Install PostgreSQL 17.12?' })).toBeInTheDocument()
  expect(installPostgresUpdate).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Install update' }))
  await waitFor(() => expect(installPostgresUpdate).toHaveBeenCalledWith('token', '17.12'))
  expect(await screen.findByText('Checking the release.')).toBeInTheDocument()
})

it('explains how to load an updated controller when the Pi is still using an older one', async () => {
  getPostgresUpdate.mockResolvedValue({ phase: 'unsupported', message: 'Restart the Pi to load the latest appliance controller.' })

  render(<PostgresUpdateCard token="token" />)
  expect(await screen.findByText(/restart the pi/i)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Check for updates' })).not.toBeInTheDocument()
})
