import { checkPostgresUpdate, getPostgresUpdate, installPostgresUpdate, type PostgresUpdateStatus } from '@wherehouse/api-client'
import { useEffect, useState } from 'react'

import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/wherehouse/ConfirmDialog'
import { StatusMessage } from '@/components/wherehouse/StateDisplay'
import { message } from '@/shared/utils/errors'

const activePhases = new Set(['checking', 'downloading', 'backing_up', 'installing', 'rolling_back'])

export function PostgresUpdateCard({ token }: { token: string }) {
  const [status, setStatus] = useState<PostgresUpdateStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [confirmVersion, setConfirmVersion] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const busy = status !== null && activePhases.has(status.phase)
  const loaded = status !== null

  useEffect(() => {
    let mounted = true
    let timer: number
    async function refresh() {
      try {
        const result = await getPostgresUpdate(token)
        if (!mounted) return
        setStatus(result)
        setError(null)
        if (activePhases.has(result.phase)) timer = window.setTimeout(refresh, 3000)
      } catch (reason) {
        if (!mounted) return
        if (busy) timer = window.setTimeout(refresh, 3000)
        else setError(message(reason))
      }
    }
    if (busy) timer = window.setTimeout(refresh, 3000)
    else if (!loaded) void refresh()
    return () => {
      mounted = false
      window.clearTimeout(timer)
    }
  }, [busy, loaded, token])

  async function submit(version?: string) {
    setPending(true)
    setError(null)
    try {
      setStatus(version ? await installPostgresUpdate(token, version) : await checkPostgresUpdate(token))
      setConfirmVersion(null)
    } catch (reason) {
      setError(message(reason))
    } finally {
      setPending(false)
    }
  }

  const available = status?.phase === 'available' && status.availableVersion
  const unavailable = status?.phase === 'unsupported' || status?.phase === 'recovery_required'
  const failed = status?.phase === 'failed' || status?.phase === 'recovery_required'
  return (
    <section className="settings-card">
      <h3>PostgreSQL updates</h3>
      <p className="muted">Install security updates for the database on your Pi.</p>
      {status && status.phase !== 'unsupported' && (
        <p>Installed version <strong>{status.currentVersion ?? 'Unavailable'}</strong></p>
      )}
      {status && (
        <StatusMessage tone={failed ? 'error' : status.phase === 'rolled_back' ? 'warning' : status.phase === 'completed' ? 'success' : 'info'}>
          {status.message}
        </StatusMessage>
      )}
      {!status && !error && <p role="status">Reading the installed version…</p>}
      {error && !confirmVersion && <StatusMessage tone="error">{error}</StatusMessage>}
      {!unavailable && (
        <div className="backup-destination-actions">
          <Button disabled={busy || pending || (!status && !error)} onClick={() => void submit()} variant="outline">Check for updates</Button>
          {available && (
            <Button disabled={pending} onClick={() => setConfirmVersion(available)}>Install PostgreSQL {available}</Button>
          )}
        </div>
      )}
      {confirmVersion && (
        <ConfirmDialog
          busy={pending}
          confirmLabel="Install update"
          description="WhereHouse will verify a local backup and restart the database. The app may disconnect briefly while the Pi finishes the update."
          error={error}
          onCancel={() => { setConfirmVersion(null); setError(null) }}
          onConfirm={() => submit(confirmVersion)}
          open
          title={`Install PostgreSQL ${confirmVersion}?`}
        />
      )}
    </section>
  )
}
