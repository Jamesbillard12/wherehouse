import { ApiError, getStorageStatus, setupExternalStorage, type ApplianceStorageStatus, type StorageDevice } from '@wherehouse/api-client'
import { useCallback, useEffect, useState } from 'react'

import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { LoadingState, StatusMessage } from '@/components/wherehouse/StateDisplay'
import { message } from '@/shared/utils/errors'

const eraseConfirmation = 'ERASE AND USE THIS DRIVE'

function setupActive(status: ApplianceStorageStatus | null) {
  return status?.phase === 'preparing' || status?.phase === 'migrating'
}

export function useExternalDriveSetup(token: string, enabled = true) {
  const [status, setStatus] = useState<ApplianceStorageStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [checking, setChecking] = useState(false)
  const moving = setupActive(status)
  const busy = starting || checking || moving

  const refresh = useCallback(async () => {
    try {
      setStatus(await getStorageStatus(token))
      setError(null)
      return true
    } catch (reason) {
      setError(message(reason))
      return reason instanceof ApiError && reason.status < 500
    }
  }, [token])

  useEffect(() => {
    if (!enabled) return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    async function load() {
      if (!await refresh() && active) timer = setTimeout(() => void load(), 3000)
    }
    void load()
    return () => { active = false; clearTimeout(timer) }
  }, [enabled, refresh])

  useEffect(() => {
    if (!enabled || starting || (!checking && !moving)) return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    let unmatched = 0
    async function poll() {
      try {
        const latest = await getStorageStatus(token)
        if (!active) return
        if (setupActive(latest) || latest.primary === 'external' || latest.phase === 'failed') {
          setStatus(latest)
          setChecking(false)
          setError(null)
        } else if (checking && ++unmatched >= 6) {
          setStatus(latest)
          setChecking(false)
          setError('Could not confirm the setup request. Check the drive before trying again.')
        }
      } catch {
        // The API is restarted during migration. Keep polling for the host's result.
      }
      if (active) timer = setTimeout(() => void poll(), 3000)
    }
    timer = setTimeout(() => void poll(), 2000)
    return () => { active = false; clearTimeout(timer) }
  }, [checking, enabled, moving, starting, token])

  async function start(drive: StorageDevice, confirmation?: string) {
    if (busy) return
    setStarting(true)
    setError(null)
    try {
      const options = confirmation === undefined
        ? { filesystem_uuid: drive.filesystemUuid ?? '' }
        : { confirmation }
      await setupExternalStorage(token, drive.id, options)
      setChecking(true)
    } catch (reason) {
      if (reason instanceof ApiError && reason.status < 500) setError(message(reason))
      else setChecking(true)
    } finally {
      setStarting(false)
    }
  }

  return { status, busy, error, refresh, start }
}

function isPrepared(status: ApplianceStorageStatus, disk: StorageDevice) {
  return status.device?.id === disk.id && Boolean(status.filesystemUuid)
    && status.filesystemUuid === disk.filesystemUuid && disk.filesystem === 'ext4'
}

export function ExternalDriveSetup({ setup, canManage }: {
  setup: ReturnType<typeof useExternalDriveSetup>
  canManage: boolean
}) {
  const { status, busy, error, refresh, start } = setup
  const [selected, setSelected] = useState<StorageDevice | null>(null)
  const [confirmation, setConfirmation] = useState('')
  const drives = status?.devices.filter((drive) => drive.selectable && drive.mountPoints.length === 0) ?? []

  function close() {
    setSelected(null)
    setConfirmation('')
  }

  return (
    <>
      {busy ? (
        <StatusMessage>{status?.message && setupActive(status) ? status.message : 'Checking storage setup…'} WhereHouse may briefly disconnect. Keep the drive plugged in.</StatusMessage>
      ) : (
        <>
          {status?.phase === 'failed' && <StatusMessage tone="error">{status.message}</StatusMessage>}
          {error && <StatusMessage tone="error">{error}</StatusMessage>}
          {!status && !error && <LoadingState label="Checking for USB drives…" />}
          {status && !drives.length && <p>No supported unmounted USB drive detected.</p>}
          {status && drives.map((drive) => (
            <div className="backup-destination-header" key={drive.id}>
              <div>
                <strong>{drive.model ?? 'USB drive'}</strong>
                <small>{(drive.capacityBytes / 1_000_000_000).toFixed(0)} GB · {drive.filesystem ?? 'Unformatted'}</small>
              </div>
              {canManage && (isPrepared(status, drive)
                ? <Button onClick={() => void start(drive)}>Use prepared drive</Button>
                : <Button onClick={() => setSelected(drive)}>Set up drive</Button>)}
            </div>
          ))}
          <Button onClick={() => void refresh()} variant="outline">Check for drives</Button>
        </>
      )}
      {selected && (
        <AlertDialog open onOpenChange={(open) => { if (!open) close() }}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Erase and use {selected.model ?? 'this USB drive'}?</AlertDialogTitle>
              <AlertDialogDescription>
                Every file on this {Math.round(selected.capacityBytes / 1_000_000_000)} GB drive will be erased. WhereHouse will copy its data to the drive and keep the original SD card copy.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <label className="grid gap-2">
              Type {eraseConfirmation} to confirm
              <Input autoComplete="off" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} />
            </label>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <Button disabled={confirmation !== eraseConfirmation} onClick={() => {
                void start(selected, confirmation)
                close()
              }} variant="destructive">Erase and set up drive</Button>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      )}
    </>
  )
}
