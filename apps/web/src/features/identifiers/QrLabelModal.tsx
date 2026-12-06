import QRCode from 'qrcode'
import { useEffect, useRef, useState } from 'react'

import {
  createIdentifier,
  previewIdentifierLabel,
  printIdentifierLabel,
  type IdentifierTargetType,
  type LabelFormat,
  type PhysicalIdentifier,
} from '@wherehouse/api-client'

import { PhysicalLabelDialog } from '@/components/wherehouse/PhysicalLabelDialog'

type QrPreview = { identifier: PhysicalIdentifier; image: string }
type PrinterPreview = { publicId: string; format: LabelFormat; png: string | null }

export function QrLabelModal({ code, name, onClose, targetId, targetType, token }: {
  code: string
  name: string
  onClose: () => void
  targetId: string
  targetType: IdentifierTargetType
  token: string
}) {
  const [preview, setPreview] = useState<QrPreview>()
  const [format, setFormat] = useState<LabelFormat>('standard')
  const [printerPreview, setPrinterPreview] = useState<PrinterPreview>()
  const [error, setError] = useState('')
  const operationId = useRef('')

  useEffect(() => {
    let active = true
    void createIdentifier(token, targetType, targetId, 'qr').then(async (identifier) => {
      const image = await QRCode.toDataURL(identifier.payload, { margin: 4, width: 420 })
      if (active) setPreview({ identifier, image })
    }).catch(() => {
      if (!active) return
      setError('The QR label could not be generated. Close this dialog and try again.')
    })
    return () => { active = false }
  }, [targetId, targetType, token])

  useEffect(() => {
    if (!preview) return
    const controller = new AbortController()
    const { workspace_id: workspaceId, public_id: publicId } = preview.identifier
    void previewIdentifierLabel(token, workspaceId, publicId, format, controller.signal)
      .catch(() => ({ png: null }))
      .then(({ png }) => {
        if (!controller.signal.aborted) setPrinterPreview({ publicId, format, png })
      })
    return () => controller.abort()
  }, [format, preview, token])

  const selectedPreview = printerPreview?.publicId === preview?.identifier.public_id
    && printerPreview?.format === format ? printerPreview : undefined

  async function print() {
    if (!preview) throw new Error('The QR label is still being created.')
    // getRandomValues is also available on the appliance's local HTTP origin.
    operationId.current ||= Array.from(
      crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0'),
    ).join('')
    return printIdentifierLabel(
      token, preview.identifier.workspace_id, preview.identifier.public_id, operationId.current, format,
    )
  }

  return <PhysicalLabelDialog
    code={code}
    error={error}
    format={format}
    name={name}
    onClose={onClose}
    onFormatChange={setFormat}
    onPrint={print}
    printPreview={selectedPreview?.png ? `data:image/png;base64,${selectedPreview.png}` : undefined}
    previewLoading={!!preview && !selectedPreview}
    qrCode={preview?.image ?? ''}
  />
}
