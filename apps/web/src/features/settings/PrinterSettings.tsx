import { getPrinterOptions, selectLabelPrinter, type PrinterOptions } from '@wherehouse/api-client'
import { useCallback, useEffect, useId, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { LoadingState, StatusMessage } from '@/components/wherehouse/StateDisplay'
import { message } from '@/shared/utils/errors'

export function PrinterSettings({ token }: { token: string }) {
  const pickerId = useId()
  const [options, setOptions] = useState<PrinterOptions>()
  const [choice, setChoice] = useState<string | null>(null)
  const [scanning, setScanning] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    setScanning(true)
    setError(null)
    try {
      const result = await getPrinterOptions(token)
      setOptions(result)
      setChoice(result.selectedId)
    } catch (reason) {
      setError(message(reason))
    } finally {
      setScanning(false)
    }
  }, [token])

  useEffect(() => { void refresh() }, [refresh])

  const current = options?.printers.find(printer => printer.id === options.selectedId)
  const candidate = options?.printers.find(printer => printer.id === choice)
  const items = options?.printers.map(printer => ({
    value: printer.id,
    label: `${printer.name} · ${printer.connectionType === 'Usb' ? 'USB' : 'Network'}${printer.configured ? '' : ' · Ready to add'}`,
  })) ?? []

  async function save() {
    if (!candidate || saving) return
    setSaving(true)
    setSuccess(null)
    setError(null)
    try {
      await selectLabelPrinter(token, candidate.id)
      setSuccess(`${candidate.name} is selected for QR labels.`)
      await refresh()
    } catch (reason) {
      setError(message(reason))
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <h2>Printers</h2>
      <section className="settings-card">
        <h3>QR label printer</h3>
        {options && <p>{current ? `Selected: ${current.name}` : 'Choose a printer for QR labels.'}</p>}
        {scanning && !options && <LoadingState label="Looking for printers…" />}
        {!!items.length && (
          <div className="grid gap-2">
            <label htmlFor={pickerId}>Printer</label>
            <Select items={items} value={choice} disabled={scanning || saving}
              onValueChange={(value) => { setChoice(value); setSuccess(null) }}>
              <SelectTrigger id={pickerId} className="w-full"><SelectValue placeholder="Select a printer" /></SelectTrigger>
              <SelectContent>{items.map(item => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectContent>
            </Select>
          </div>
        )}
        {!scanning && options && !items.length && <p>No compatible printers found. Turn on the printer, connect it to the Pi’s network, and scan again.</p>}
        {options && !options.discoveryAvailable && <StatusMessage tone="warning">Network discovery is unavailable. You can still choose a configured printer.</StatusMessage>}
        {error && <StatusMessage tone="error">{error}</StatusMessage>}
        {success && <StatusMessage tone="success">{success}</StatusMessage>}
        <div className="flex flex-wrap items-center gap-3">
          <Button size="lg" disabled={!candidate || candidate.id === options?.selectedId || scanning}
            pending={saving} onClick={() => void save()}>{candidate?.configured === false ? 'Add and use printer' : 'Use printer'}</Button>
          <Button size="lg" variant="outline" pending={scanning} disabled={saving} onClick={() => void refresh()}>
            {scanning ? 'Scanning…' : 'Scan for printers'}
          </Button>
        </div>
      </section>
    </>
  )
}
