import type { LabelPrintResult } from '@wherehouse/api-client'
import { Printer } from 'lucide-react'
import { useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { StatusMessage } from '@/components/wherehouse/StateDisplay'

function PrintFeedback({ result }: { result: LabelPrintResult }) {
  switch (result.status) {
    case 'queued':
      return <StatusMessage tone="success">Label queued on the Pi. CUPS job {result.job_id}.</StatusMessage>
    case 'conflict':
      return <StatusMessage tone="error">This print request refers to a different QR code. Reopen the label to try again.</StatusMessage>
    case 'uncertain':
      return <StatusMessage tone="warning">The Pi could not confirm submission. Retrying this request will check for the same job before sending a label.</StatusMessage>
    case 'unavailable':
    case 'offline':
    case 'not_configured': {
      const message = {
        unavailable: 'The Pi print service is unavailable.',
        offline: 'The configured label printer is offline or unavailable.',
        not_configured: 'Check the media settings for the wherehouse-labels CUPS queue on the Pi.',
      }[result.status]
      return (
        <StatusMessage tone="warning">
          <p>{message}</p>
          {result.devices.length > 0 ? <p>Seen on the network: {result.devices.join(', ')}.</p> : (
            result.discovery_available
              ? <p>The Pi found no network printers. Check the printer’s power and network connection.</p>
              : <p>The Pi could not complete printer discovery.</p>
          )}
        </StatusMessage>
      )
    }
  }
}

export function PhysicalLabelDialog({ code, error, name, onClose, onPrint, printPreview, previewLoading = false, qrCode }: {
  code: string
  error?: string
  name: string
  onClose: () => void
  onPrint: () => Promise<LabelPrintResult>
  printPreview?: string
  previewLoading?: boolean
  qrCode: string
}) {
  const busy = useRef(false)
  const [pending, setPending] = useState(false)
  const [result, setResult] = useState<LabelPrintResult>()
  const [printError, setPrintError] = useState('')
  const queued = result?.status === 'queued'

  async function submit() {
    if (busy.current || queued) return
    busy.current = true
    setPending(true)
    setPrintError('')
    setResult(undefined)
    try {
      setResult(await onPrint())
    } catch (reason) {
      setPrintError(reason instanceof Error ? reason.message : 'Printing could not be confirmed.')
    } finally {
      busy.current = false
      setPending(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy.current) onClose() }}>
      <DialogContent className="item-label-dialog gap-0 p-0 sm:max-w-[430px]" showCloseButton={!pending}>
        <DialogHeader className="label-dialog-heading">
          <DialogTitle>Print QR label</DialogTitle>
          <DialogDescription>Send one QR label for {name} to the printer on your Pi.</DialogDescription>
        </DialogHeader>
        {printPreview ? (
          <div className="item-label-print item-label-print--media">
            <img alt={`Print layout for ${name}, ${code}`} src={printPreview} />
          </div>
        ) : (
          <div className="item-label-print">
            {qrCode ? <img alt={`QR code for ${code}`} src={qrCode} /> : error ? <p className="form-error" role="alert">{error}</p> : <div aria-label="Generating QR code" className="label-qr-loading" role="status" />}
            <strong>{name}</strong>
            <span>{code}</span>
            {qrCode && (previewLoading ? (
              <p role="status">Loading the printer’s layout…</p>
            ) : <p>Printer layout unavailable.</p>)}
          </div>
        )}
        {result || printError ? (
          <div className="px-4 pb-3">
            {result && <PrintFeedback result={result} />}
            {printError && <StatusMessage tone="error">{printError}</StatusMessage>}
          </div>
        ) : null}
        <DialogFooter className="label-actions">
          <DialogClose disabled={pending} render={<Button size="lg" type="button" variant="outline" />}>
            {queued ? 'Done' : 'Close'}
          </DialogClose>
          {!queued && (
            <Button disabled={!qrCode || previewLoading || result?.status === 'conflict'} onClick={() => void submit()} pending={pending} size="lg">
              {!pending && <Printer aria-hidden="true" />}
              {pending ? 'Checking printer…' : 'Print QR label'}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
