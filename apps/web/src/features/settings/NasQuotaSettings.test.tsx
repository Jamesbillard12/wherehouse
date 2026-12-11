import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { NasQuotaSettings } from './NasQuotaSettings'

const { saveQuota } = vi.hoisted(() => ({ saveQuota: vi.fn() }))
vi.mock('@wherehouse/api-client', () => ({ setNetworkStorageQuota: saveQuota }))

const gib = 1024 ** 3
const quota = {
  limitBytes: 10 * gib, usedBytes: 10 * gib, limitFiles: 1000, usedFiles: 800,
  maximumNewLimitGiB: 20, reservedBytes: 2 * gib,
}

it('shows enforced usage and sends an owner quota change in GiB', async () => {
  const refresh = vi.fn().mockResolvedValue(undefined)
  render(<NasQuotaSettings quota={quota} isOwner token="session" onSaved={refresh} />)

  expect(screen.getByRole('meter', { name: 'Shared folder space used' })).toBeInTheDocument()
  expect(screen.getByText(/reached its quota/i)).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Shared folder limit (GiB)'), { target: { value: '12' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save quota' }))
  await waitFor(() => expect(saveQuota).toHaveBeenCalledWith('session', 12))
  expect(refresh).toHaveBeenCalled()
})

it('shows usage without a quota form to a non-owner', () => {
  render(<NasQuotaSettings quota={quota} isOwner={false} token="session" onSaved={vi.fn()} />)

  expect(screen.getByRole('meter', { name: 'Shared folder space used' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Save quota' })).not.toBeInTheDocument()
})
