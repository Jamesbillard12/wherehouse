import { completeDropbox } from '@wherehouse/api-client'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import { DropboxConnectDialog } from './DropboxConnectDialog'

vi.mock('@wherehouse/api-client', () => ({ completeDropbox: vi.fn() }))

it('accepts a one-time Dropbox code inside WhereHouse', async () => {
  const onConnected = vi.fn()
  const user = userEvent.setup()
  vi.mocked(completeDropbox).mockResolvedValue(undefined)
  render(<DropboxConnectDialog
    authorization={{ authorization_url: 'https://www.dropbox.com/oauth2/authorize', state: 'binding' }}
    onClose={vi.fn()} onConnected={onConnected} token="session"
  />)

  expect(screen.getByRole('link', { name: 'Open Dropbox in a new tab' })).toHaveAttribute('target', '_blank')
  await user.type(screen.getByRole('textbox', { name: 'Authorization code' }), 'one-time-code')
  await user.click(screen.getByRole('button', { name: 'Connect Dropbox' }))

  expect(completeDropbox).toHaveBeenCalledWith('session', 'binding', 'one-time-code')
  expect(onConnected).toHaveBeenCalledOnce()
})
