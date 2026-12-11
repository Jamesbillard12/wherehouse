import { getBackupHistory, type BackupHistoryEntry, type BackupScheduleDestination } from '@wherehouse/api-client'
import { useEffect, useId, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { LoadingState, StatusMessage } from '@/components/wherehouse/StateDisplay'
import { formatDate } from '@/shared/utils/date'
import { message } from '@/shared/utils/errors'

const choices = [
  { value: 'local', label: 'Local storage' },
  { value: 'dropbox', label: 'Dropbox' },
] satisfies { value: BackupScheduleDestination; label: string }[]

export function BackupHistoryCard({ token, sources }: { token: string; sources: BackupScheduleDestination[] }) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const [source, setSource] = useState<BackupScheduleDestination>()
  const [data, setData] = useState<{ source: BackupScheduleDestination; entries?: BackupHistoryEntry[]; error?: string }>()
  const selected = source && sources.includes(source) ? source : sources[0]

  useEffect(() => {
    if (!open || !selected) return
    let active = true
    setData(undefined)
    void getBackupHistory(token, selected).then(
      entries => { if (active) setData({ source: selected, entries }) },
      reason => { if (active) setData({ source: selected, error: message(reason) }) },
    )
    return () => { active = false }
  }, [open, selected, token])

  if (!selected) return null
  const result = data?.source === selected ? data : undefined
  return <section className="settings-card">
    <h3>Backup history</h3>
    <Button variant="outline" onClick={() => setOpen(true)}>View stored backups</Button>
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Stored backups</DialogTitle>
          <DialogDescription>Recent backup files at the selected destination.</DialogDescription>
        </DialogHeader>
        <label htmlFor={id}>Destination</label>
        <Select value={selected} onValueChange={value => { if (value) setSource(value) }}>
          <SelectTrigger id={id}><SelectValue /></SelectTrigger>
          <SelectContent>{choices.filter(choice => sources.includes(choice.value)).map(
            choice => <SelectItem key={choice.value} value={choice.value}>{choice.label}</SelectItem>,
          )}</SelectContent>
        </Select>
        {!result ? <LoadingState label="Loading backup history…" /> : result.error
          ? <StatusMessage tone="error">{result.error}</StatusMessage> : result.entries?.length
            ? <ul className="grid max-h-60 gap-3 overflow-auto">{result.entries.map(entry => (
              <li key={entry.key} className="grid gap-1">
                <strong>{entry.stored_at ? formatDate(entry.stored_at) : 'Date unavailable'}</strong>
                <small className="muted">{(entry.size / 1024 ** 2).toLocaleString(undefined, { maximumFractionDigits: 2 })} MiB</small>
              </li>
            ))}</ul> : <p>No backups are stored at this destination.</p>}
      </DialogContent>
    </Dialog>
  </section>
}
