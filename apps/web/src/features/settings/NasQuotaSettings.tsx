import { setNetworkStorageQuota, type NasQuotaStatus } from '@wherehouse/api-client'
import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { StatusMessage } from '@/components/wherehouse/StateDisplay'
import { message } from '@/shared/utils/errors'

const gib = 1024 ** 3
const toGiB = (bytes: number) => (bytes / gib).toLocaleString(undefined, { maximumFractionDigits: 2 })

export function NasQuotaSettings({ quota, isOwner, token, onSaved }: {
  quota: NasQuotaStatus
  isOwner: boolean
  token: string
  onSaved: () => Promise<unknown>
}) {
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const maximum = Math.max(quota.maximumNewLimitGiB, (quota.limitBytes ?? 0) / gib)

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const requested = Number(new FormData(event.currentTarget).get('limitGiB'))
    setSaving(true)
    setError(null)
    try {
      await setNetworkStorageQuota(token, requested)
      await onSaved()
    } catch (failure) {
      setError(message(failure))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="settings-card">
      <h3>Shared folder quota</h3>
      {quota.limitBytes ? <>
        <p>{toGiB(quota.usedBytes)} GiB used of {toGiB(quota.limitBytes)} GiB</p>
        <meter aria-label="Shared folder space used" min={0} max={quota.limitBytes}
          value={Math.min(quota.usedBytes, quota.limitBytes)} />
        {quota.limitFiles ? <p>{quota.usedFiles.toLocaleString()} of {quota.limitFiles.toLocaleString()} filesystem entries used</p> : null}
        {quota.usedBytes >= quota.limitBytes || (quota.limitFiles && quota.usedFiles >= quota.limitFiles)
          ? <StatusMessage tone="warning">Shared has reached its quota. Remove files to resume writes.</StatusMessage> : null}
      </> : <p>The filesystem quota is not yet set up.</p>}
      <p className="muted">Quota increases leave at least {toGiB(quota.reservedBytes)} GiB for other storage on this drive.</p>
      {isOwner && maximum >= 1 ? <form onSubmit={(event) => void save(event)}>
        <label>Shared folder limit (GiB)
          <Input key={quota.limitBytes} type="number" name="limitGiB" min={1} max={maximum} step={1}
            defaultValue={quota.limitBytes ? quota.limitBytes / gib : undefined} required />
        </label>
        <Button pending={saving} type="submit">Save quota</Button>
      </form> : null}
      {error ? <StatusMessage tone="error">{error}</StatusMessage> : null}
    </section>
  )
}
