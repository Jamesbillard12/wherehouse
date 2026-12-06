import { getPrinterOptions, selectLabelPrinter } from '@wherehouse/api-client'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import { PrinterSettings } from './PrinterSettings'

vi.mock('@wherehouse/api-client', () => ({ getPrinterOptions: vi.fn(), selectLabelPrinter: vi.fn() }))

it('switches the label destination only after an owner confirms the selected printer', async () => {
  const user = userEvent.setup()
  const old = { id: 'queue:old', name: 'Old label printer', connectionType: 'Usb' as const, configured: true }
  const network = { id: 'ipp:discovered', name: 'Network label printer', connectionType: 'Network' as const, configured: false }
  const added = { ...network, id: 'queue:new', configured: true }
  vi.mocked(getPrinterOptions)
    .mockResolvedValueOnce({ selectedId: old.id, discoveryAvailable: true, printers: [old, network] })
    .mockResolvedValue({ selectedId: added.id, discoveryAvailable: true, printers: [old, added] })
  vi.mocked(selectLabelPrinter).mockResolvedValue({ selectedId: added.id })
  render(<PrinterSettings token="owner-token" />)

  expect(await screen.findByText('Selected: Old label printer')).toBeInTheDocument()
  await user.click(screen.getByRole('combobox', { name: 'Printer' }))
  await user.click(await screen.findByRole('option', { name: /Network label printer/ }))
  expect(selectLabelPrinter).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'Add and use printer' }))
  expect(selectLabelPrinter).toHaveBeenCalledWith('owner-token', network.id)
  expect(await screen.findByText('Selected: Network label printer')).toBeInTheDocument()
})
