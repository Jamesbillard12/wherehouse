import {
  ApiError, getBackupRestoreStatus, listRestoreBackups, startBackupRestore,
  type BackupRestoreStatus, type BackupScheduleDestination, type RestoreBackup,
} from '@wherehouse/api-client'
import { useEffect, useId, useState, type FormEvent } from 'react'

import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { LoadingState, StatusMessage } from '@/components/wherehouse/StateDisplay'
import { formatDate } from '@/shared/utils/date'
import { message } from '@/shared/utils/errors'

const confirmPhrase = 'RESTORE BACKUP'
const sources = [
  { value: 'local', label: 'Local storage' },
  { value: 'dropbox', label: 'Dropbox' },
] satisfies { value: BackupScheduleDestination; label: string }[]

function isRunning(status: BackupRestoreStatus | null | undefined) {
  return status?.phase === 'preparing' || status?.phase === 'activating'
}

export function BackupRestoreCard({ token, dropboxConnected }: { token: string; dropboxConnected: boolean }) {
  const destinationId = useId()
  const backupId = useId()
  const [status, setStatus] = useState<BackupRestoreStatus | null>()
  const [statusError, setStatusError] = useState<string | null>(null)
  const [reconnecting, setReconnecting] = useState(false)
  const [open, setOpen] = useState(false)
  const [provider, setProvider] = useState<BackupScheduleDestination>('local')
  const [backups, setBackups] = useState<RestoreBackup[]>()
  const [selected, setSelected] = useState<RestoreBackup>()
  const [optionError, setOptionError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [operationId, setOperationId] = useState<string>()
  const [confirmation, setConfirmation] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [restoreError, setRestoreError] = useState<string | null>(null)
  const running = isRunning(status)

  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout> | undefined
    async function refresh() {
      try {
        const next = await getBackupRestoreStatus(token)
        if (!active) return
        setStatus(next)
        setStatusError(null)
        setReconnecting(false)
        if (isRunning(next)) timer = setTimeout(() => void refresh(), 2500)
      } catch (reason) {
        if (!active) return
        if (running && reason instanceof ApiError && reason.status === 401) {
          window.location.reload()
        } else if (running) {
          setReconnecting(true)
          timer = setTimeout(() => void refresh(), 2500)
        } else if (reason instanceof ApiError && reason.status === 404) {
          setStatus(null)
        } else {
          setStatusError(message(reason))
          timer = setTimeout(() => void refresh(), 5000)
        }
      }
    }
    void refresh()
    return () => { active = false; clearTimeout(timer) }
  }, [token, running])

  useEffect(() => {
    if (!open) return
    let active = true
    setBackups(undefined)
    setSelected(undefined)
    setOptionError(null)
    void listRestoreBackups(token, provider).then(
      items => { if (active) setBackups(items) },
      reason => { if (active) setOptionError(message(reason)) },
    )
    return () => { active = false }
  }, [token, open, provider, attempt])

  function review() {
    setOpen(false)
    setConfirmation('')
    setRestoreError(null)
    const bytes = crypto.getRandomValues(new Uint8Array(16))
    setOperationId(Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join(''))
  }

  async function restore(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting || !operationId || !selected || confirmation !== confirmPhrase) return
    setSubmitting(true)
    setRestoreError(null)
    try {
      setStatus(await startBackupRestore(token, { provider, key: selected.key, confirmation, operation_id: operationId }))
      setOperationId(undefined)
    } catch (reason) {
      setRestoreError(message(reason))
    } finally {
      setSubmitting(false)
    }
  }

  if (status === null) return null
  const availableSources = sources.filter(source => source.value === 'local' || dropboxConnected)
  const choices = (backups ?? []).map(backup => ({
    value: backup.key,
    label: `${formatDate(backup.created_at)} · ${backup.key.slice(-17, -9)}`,
  }))
  const selectedLabel = choices.find(choice => choice.value === selected?.key)?.label

  return (
    <section className="settings-card backup-restore-card">
      <h3>Restore from backup</h3>
      <p className="muted">Recover this appliance’s data and photos from a backup made on this Pi.</p>
      {statusError ? <StatusMessage tone="error">{statusError}</StatusMessage> : null}
      {status?.message ? (
        <StatusMessage tone={status.phase === 'completed' ? 'success'
          : status.phase === 'failed' || status.phase === 'recovery_required' ? 'error' : 'info'}>
          {reconnecting ? 'Waiting for the Pi to come back online…' : status.message}
        </StatusMessage>
      ) : null}
      <Button variant="outline" className="justify-self-start" disabled={!status || running || status.phase === 'recovery_required'}
        onClick={() => {
          if (!dropboxConnected) setProvider('local')
          setOpen(true)
        }}>Choose a backup</Button>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Choose a backup</DialogTitle>
            <DialogDescription>Select a backup to review before restoring this Pi.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <label htmlFor={destinationId}>Backup location</label>
            <Select items={availableSources} value={provider} onValueChange={value => {
              if (value !== 'local' && value !== 'dropbox') return
              setSelected(undefined)
              setBackups(undefined)
              setProvider(value)
            }}>
              <SelectTrigger id={destinationId} className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>{availableSources.map(source => <SelectItem key={source.value} value={source.value}>{source.label}</SelectItem>)}</SelectContent>
            </Select>
          </div>
          {optionError ? (
            <div className="grid gap-2">
              <StatusMessage tone="error">{optionError}</StatusMessage>
              <Button variant="outline" onClick={() => setAttempt(value => value + 1)}>Try again</Button>
            </div>
          ) : !backups ? (
            <LoadingState label="Looking for backups…" />
          ) : backups.length === 0 ? (
            <p className="muted">There are no compatible backups from this Pi here. Create a new backup to get a restore point. Earlier backups can be restored using the administrator tool.</p>
          ) : (
            <div className="grid gap-2">
              <label htmlFor={backupId}>Backup</label>
              <Select items={choices} value={selected?.key ?? null}
                onValueChange={value => setSelected(backups.find(backup => backup.key === value))}>
                <SelectTrigger id={backupId} className="w-full"><SelectValue placeholder="Select a backup" /></SelectTrigger>
                <SelectContent>{choices.map(choice => <SelectItem key={choice.value} value={choice.value}>{choice.label}</SelectItem>)}</SelectContent>
              </Select>
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button disabled={!selected} onClick={review}>Review restore</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog open={Boolean(operationId)} onOpenChange={next => { if (!next && !submitting) setOperationId(undefined) }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Restore this Pi?</AlertDialogTitle>
            <AlertDialogDescription>
              Restoring {selectedLabel ? `the backup from ${selectedLabel}` : 'this backup'} replaces the active data
              and photos for every household. Changes made after that backup will disappear from the app.
              WhereHouse will go offline briefly. Sign back in with an account from the backup.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <form className="grid gap-4" onSubmit={event => void restore(event)}>
            <label className="grid gap-2">
              Type {confirmPhrase} to continue
              <Input autoComplete="off" spellCheck={false} disabled={submitting} value={confirmation}
                onChange={event => setConfirmation(event.target.value)} />
            </label>
            {restoreError ? <StatusMessage tone="error">{restoreError}</StatusMessage> : null}
            <AlertDialogFooter>
              <AlertDialogCancel disabled={submitting}>Cancel</AlertDialogCancel>
              <Button type="submit" variant="destructive" pending={submitting} disabled={confirmation !== confirmPhrase}>
                {submitting ? 'Starting restore…' : 'Restore backup'}
              </Button>
            </AlertDialogFooter>
          </form>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  )
}
