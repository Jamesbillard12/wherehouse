import {
  getBackupSchedule, saveBackupSchedule, type BackupSchedule, type BackupScheduleDestination,
  type BackupScheduleSettings,
} from '@wherehouse/api-client'
import { type FormEvent, useEffect, useId, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { LoadingState, StatusMessage } from '@/components/wherehouse/StateDisplay'
import { message } from '@/shared/utils/errors'

const frequencies = [
  { value: 'off', label: 'Off' },
  { value: 'daily', label: 'Daily' },
  { value: 'weekly', label: 'Weekly' },
] satisfies { value: BackupScheduleSettings['frequency']; label: string }[]
const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const weekdays = days.map((label, value) => ({ label, value }))
const destinations = [
  { value: 'local', label: 'Local storage' },
  { value: 'dropbox', label: 'Dropbox' },
] satisfies { value: BackupScheduleDestination; label: string }[]

function formatRun(timestamp: string, zone: string) {
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
    timeZone: zone, timeZoneName: 'short',
  }).format(new Date(timestamp))
}

function timeZoneLabel(zone: string) {
  return new Intl.DateTimeFormat(undefined, { timeZone: zone, timeZoneName: 'longGeneric' })
    .formatToParts().find(part => part.type === 'timeZoneName')?.value ?? zone
}

function editable(schedule: BackupSchedule): BackupScheduleSettings {
  const { frequency, time, timeZone, weekday, destinations, retentionCount } = schedule
  return { frequency, time, timeZone, weekday, destinations, retentionCount }
}

export function BackupScheduleCard({ token, dropboxConnected }: { token: string; dropboxConnected: boolean }) {
  const titleId = useId()
  const frequencyId = useId()
  const weekdayId = useId()
  const timeId = useId()
  const retentionId = useId()
  const [schedule, setSchedule] = useState<BackupSchedule | null>()
  const [form, setForm] = useState<BackupScheduleSettings>()
  const [loadingError, setLoadingError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout>
    async function refresh() {
      try {
        const status = await getBackupSchedule(token)
        if (!active) return
        setSchedule(status)
        setLoadingError(null)
        if (status) setForm(current => current ?? {
          ...editable(status),
          timeZone: status.frequency === 'off' && !status.lastRunAt
            ? Intl.DateTimeFormat().resolvedOptions().timeZone || status.timeZone
            : status.timeZone,
        })
      } catch (reason) {
        if (active) setLoadingError(message(reason))
      } finally {
        if (active) timer = setTimeout(() => void refresh(), 15000)
      }
    }
    void refresh()
    return () => { active = false; clearTimeout(timer) }
  }, [token])

  if (schedule === null) return null
  if (!schedule || !form) return loadingError
    ? <div className="settings-card"><h3>Backup schedule</h3><StatusMessage tone="error">{loadingError}</StatusMessage></div>
    : <LoadingState className="settings-card" label="Loading backup schedule…" />

  function change(patch: Partial<BackupScheduleSettings>) {
    setForm(current => current ? { ...current, ...patch } : current)
    setSaved(false)
    setError(null)
  }

  async function save(event: FormEvent<HTMLFormElement>, settings: BackupScheduleSettings) {
    event.preventDefault()
    if (saving) return
    setSaving(true)
    setSaved(false)
    setError(null)
    try {
      const status = await saveBackupSchedule(token, settings)
      setSchedule(status)
      setForm(editable(status))
      setSaved(true)
    } catch (reason) {
      setError(message(reason))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section aria-labelledby={titleId} className="settings-card backup-schedule-card mb-5">
      <h3 id={titleId}>Backup schedule</h3>
      <form className="backup-schedule-form" onSubmit={event => void save(event, form)}>
        <fieldset disabled={saving} className="backup-schedule-controls">
          <div className="backup-schedule-fields">
            <div className="grid gap-1.5">
              <label htmlFor={frequencyId}>Frequency</label>
              <Select items={frequencies} value={form.frequency}
                onValueChange={value => { if (value) change({ frequency: value }) }}>
                <SelectTrigger id={frequencyId} className="backup-schedule-field"><SelectValue /></SelectTrigger>
                <SelectContent>{frequencies.map(option => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            {form.frequency === 'weekly' ? <div className="grid gap-1.5">
              <label htmlFor={weekdayId}>Day</label>
              <Select items={weekdays} value={form.weekday}
                onValueChange={value => { if (value !== null) change({ weekday: value }) }}>
                <SelectTrigger id={weekdayId} className="backup-schedule-field"><SelectValue /></SelectTrigger>
                <SelectContent>{weekdays.map(option => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}</SelectContent>
              </Select>
            </div> : null}
            {form.frequency !== 'off' && <div className="grid gap-1.5">
              <label htmlFor={timeId}>Time</label>
              <Input id={timeId} className="backup-schedule-field" type="time" value={form.time} required
                onChange={event => change({ time: event.target.value })} />
            </div>}
          </div>
          {form.frequency !== 'off' && (
            <>
              <p className="backup-schedule-hint">{timeZoneLabel(form.timeZone)}</p>
              <fieldset className="backup-schedule-destinations">
                <legend>Destinations</legend>
                <div className="backup-schedule-destination-grid">
                  {destinations.map(destination => {
                    const checked = form.destinations.includes(destination.value)
                    const unavailable = destination.value === 'dropbox' && !dropboxConnected
                    return (
                      <label className="backup-schedule-target" key={destination.value}>
                        <input type="checkbox" checked={checked} disabled={unavailable && !checked}
                          onChange={event => change({ destinations: event.target.checked
                            ? [...form.destinations, destination.value]
                            : form.destinations.filter(value => value !== destination.value) })} />
                        <span>{destination.label}</span>
                      </label>
                    )
                  })}
                </div>
                {!dropboxConnected && <p className="backup-schedule-hint">Connect Dropbox above to schedule uploads.</p>}
              </fieldset>
              {schedule.retentionCount !== undefined && <div className="grid gap-1.5">
                <label htmlFor={retentionId}>Scheduled backups to keep per destination</label>
                <Input id={retentionId} className="backup-schedule-field" type="number" min={1} max={30} step={1}
                  value={form.retentionCount ?? ''} required
                  onChange={event => change({ retentionCount: event.target.valueAsNumber })} />
              </div>}
              <p className="backup-schedule-hint">WhereHouse removes older scheduled copies only after verifying a new backup. Manual backups stay available. The app may briefly disconnect while taking a snapshot.</p>
            </>
          )}
        </fieldset>
        <div className="backup-schedule-footer">
          <div className="backup-schedule-next">
            {schedule.phase === 'running' ? <p role="status">Scheduled backup is running.</p>
              : schedule.nextRunAt ? <>
                <span className="backup-schedule-hint">Next run</span>
                <time dateTime={schedule.nextRunAt}>{formatRun(schedule.nextRunAt, schedule.timeZone)}</time>
              </> : <p className="backup-schedule-hint">Scheduled backups are off.</p>}
          </div>
          <div className="backup-schedule-save">
            {saved && <span role="status" className="backup-schedule-saved">Schedule saved</span>}
            <Button type="submit" size="lg" pending={saving}
              disabled={schedule.phase === 'running' || (form.frequency !== 'off' && !form.destinations.length)}>Save schedule</Button>
          </div>
        </div>
      </form>
      {schedule.lastRunAt && <p className="backup-schedule-hint">Last run {formatRun(schedule.lastRunAt, schedule.timeZone)}</p>}
      {destinations.map(({ value, label }) => {
        const result = schedule.results[value]
        if (!result) return null
        return <div key={value}>
          {result.lastSuccessfulAt && <p>{label} last backup: {formatRun(result.lastSuccessfulAt, schedule.timeZone)}</p>}
          {result.message && <StatusMessage tone="warning">{label}: {result.message}</StatusMessage>}
        </div>
      })}
      {schedule.dropboxNeedsApproval && schedule.frequency !== 'off' && (
        <StatusMessage tone="warning">Scheduled Dropbox uploads are paused. Review and save this schedule to approve the current connection.</StatusMessage>
      )}
      {error && <StatusMessage tone="error">{error}</StatusMessage>}
    </section>
  )
}
