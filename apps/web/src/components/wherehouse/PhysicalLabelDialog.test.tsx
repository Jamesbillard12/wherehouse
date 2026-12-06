import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { PhysicalLabelDialog } from './PhysicalLabelDialog'

describe('PhysicalLabelDialog', () => {
  it('gives a generated QR label useful context and enables printing', () => {
    render(<PhysicalLabelDialog format="standard" onFormatChange={vi.fn()} code="BIN-001" name="Camping bin" onClose={vi.fn()} onPrint={vi.fn()} qrCode="data:image/png;base64,qr" />)

    expect(screen.getByRole('img', { name: 'QR code for BIN-001' })).toHaveAttribute('src', 'data:image/png;base64,qr')
    expect(screen.getByText('Camping bin')).toBeInTheDocument()
    expect(screen.getByText('BIN-001')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Print QR label' })).toBeEnabled()
  })

  it('displays the Pi’s print layout instead of the fallback QR image', () => {
    render(<PhysicalLabelDialog
      code="BIN-001"
      format="standard"
      onFormatChange={vi.fn()}
      name="Camping bin"
      onClose={vi.fn()}
      onPrint={vi.fn()}
      printPreview="data:image/png;base64,layout"
      qrCode="data:image/png;base64,qr"
    />)

    expect(screen.getByRole('img', { name: 'Print layout for Camping bin, BIN-001' }))
      .toHaveAttribute('src', 'data:image/png;base64,layout')
    expect(screen.queryByRole('img', { name: 'QR code for BIN-001' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Print QR label' })).toBeEnabled()
  })

  it('announces generation errors and keeps printing unavailable', () => {
    render(<PhysicalLabelDialog format="standard" onFormatChange={vi.fn()} code="BIN-001" error="The QR label could not be generated." name="Camping bin" onClose={vi.fn()} onPrint={vi.fn()} qrCode="" />)

    expect(screen.getByRole('alert')).toHaveTextContent('The QR label could not be generated.')
    expect(screen.getByRole('button', { name: 'Print QR label' })).toBeDisabled()
  })
})

it('queues a label through its print action and keeps the CUPS receipt visible', async () => {
  const onPrint = vi.fn().mockResolvedValue({ status: 'queued', job_id: 'wherehouse-labels-1' })
  render(<PhysicalLabelDialog format="standard" onFormatChange={vi.fn()} code="BIN-001" name="Camping bin" onClose={vi.fn()} onPrint={onPrint} qrCode="data:image/png;base64,qr" />)

  fireEvent.click(screen.getByRole('button', { name: 'Print QR label' }))
  expect(await screen.findByText('Label queued on the Pi. CUPS job wherehouse-labels-1.')).toBeInTheDocument()
  expect(onPrint).toHaveBeenCalledTimes(1)
  expect(screen.queryByRole('button', { name: 'Print QR label' })).not.toBeInTheDocument()
})

it('shows the printer found during discovery when a queue is missing', async () => {
  const onPrint = vi.fn().mockResolvedValue({
    status: 'not_configured', devices: ['Brother QL-820NWB'], discovery_available: true,
  })
  render(<PhysicalLabelDialog format="standard" onFormatChange={vi.fn()} code="BIN-001" name="Camping bin" onClose={vi.fn()} onPrint={onPrint} qrCode="data:image/png;base64,qr" />)

  fireEvent.click(screen.getByRole('button', { name: 'Print QR label' }))
  expect(await screen.findByText('Seen on the network: Brother QL-820NWB.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Print QR label' })).toBeEnabled()
})


it('lets the user choose Compact QR only and hides text in the compact fallback', async () => {
  const onFormatChange = vi.fn()
  const props = {
    code: 'BIN-001', name: 'Camping bin', onClose: vi.fn(), onFormatChange, onPrint: vi.fn(),
    qrCode: 'data:image/png;base64,qr',
  }
  const { rerender } = render(<PhysicalLabelDialog {...props} format="standard" />)
  const user = userEvent.setup()
  const format = screen.getByRole('combobox', { name: 'Label format' })
  expect(format).toHaveTextContent('QR with name and code')
  await user.click(format)
  await user.click(await screen.findByRole('option', { name: 'Compact QR only' }))
  expect(onFormatChange).toHaveBeenCalledWith('compact')
  rerender(<PhysicalLabelDialog {...props} format="compact" />)
  expect(format).toHaveTextContent('Compact QR only')
  expect(screen.queryByText('Camping bin')).toBeNull()
  expect(screen.queryByText('BIN-001')).toBeNull()
  expect(screen.getByRole('img', { name: 'QR code for BIN-001' })).toBeInTheDocument()
})
