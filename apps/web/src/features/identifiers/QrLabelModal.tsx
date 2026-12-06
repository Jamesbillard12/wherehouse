import QRCode from 'qrcode'
import { useEffect, useRef, useState } from 'react'

import {
  createIdentifier,
  previewIdentifierLabel,
  printIdentifierLabel,
  type IdentifierTargetType,
  type PhysicalIdentifier,
} from '@wherehouse/api-client'

import { PhysicalLabelDialog } from '@/components/wherehouse/PhysicalLabelDialog'

type QrPreview = { identifier: PhysicalIdentifier; image: string }

export function QrLabelModal({ code, name, onClose, targetId, targetType, token }: {
  code: string
  name: string
  onClose: () => void
  targetId: string
  targetType: IdentifierTargetType
  token: string
}) {
  const [preview, setPreview] = useState<QrPreview>()
  const [printPreview, setPrintPreview] = useState<string>()
  const [previewLoading, setPreviewLoading] = useState(true)
  const [error, setError] = useState('')
  const operationId = useRef('')

  useEffect(() => {
    let active = true
    void createIdentifier(token, targetType, targetId, 'qr').then(async (identifier) => {
      const image = await QRCode.toDataURL(identifier.payload, { margin: 4, width: 420 })
      if (!active) return
      setPreview({ identifier, image })
      try {
        const layout = await previewIdentifierLabel(token, identifier.workspace_id, identifier.public_id)
        if (active && layout.png) setPrintPreview(`data:image/png;base64,${layout.png}`)
      } catch {
        if (active) setPrintPreview(undefined)
      } finally {
        if (active) setPreviewLoading(false)
      }
    }).catch(() => {
      if (!active) return
      setPreviewLoading(false)
      setError('The QR label could not be generated. Close this dialog and try again.')
    })
    return () => { active = false }
  }, [targetId, targetType, token])

  async function print() {
    if (!preview) throw new Error('The QR label is still being created.')
    // getRandomValues is also available on the appliance's local HTTP origin.
    operationId.current ||= Array.from(
      crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0'),
    ).join('')
    return printIdentifierLabel(
      token, preview.identifier.workspace_id, preview.identifier.public_id, operationId.current,
    )
  }

  return <PhysicalLabelDialog
    code={code}
    error={error}
    name={name}
    onClose={onClose}
    onPrint={print}
    printPreview={printPreview}
    previewLoading={previewLoading}
    qrCode={preview?.image ?? ''}
  />
}
