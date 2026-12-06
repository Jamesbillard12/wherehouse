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
    dateStyle: 'medium', timeStyle: 'short', timeZone: zone,
  }).format(new Date(timestamp))
}

function editable(schedule: BackupSchedule): BackupScheduleSettings {
  const { frequency, time, timeZone, weekday, destinations } = schedule
  return { frequency, time, timeZone, weekday, destinations }
}

export function BackupScheduleCard({ token, dropboxConnected }: { token: string; dropboxConnected: boolean }) {
  const frequencyId = useId()
  const weekdayId = useId()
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
    <section className="settings-card mb-5">
      <h3>Backup schedule</h3>
      <form className="grid gap-4" onSubmit={event => void save(event, form)}>
        <fieldset disabled={saving} className="grid gap-4">
          <div className="grid gap-2">
            <label htmlFor={frequencyId}>Frequency</label>
            <Select items={frequencies} value={form.frequency}
              onValueChange={value => { if (value) change({ frequency: value }) }}>
              <SelectTrigger id={frequencyId}><SelectValue /></SelectTrigger>
              <SelectContent>{frequencies.map(option => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}</SelectContent>
            </Select>
          </div>
          {form.frequency !== 'off' ? (
            <>
              {form.frequency === 'weekly' ? <div className="grid gap-2">
                <label htmlFor={weekdayId}>Day</label>
                <Select items={weekdays} value={form.weekday}
                  onValueChange={value => { if (value !== null) change({ weekday: value }) }}>
                  <SelectTrigger id={weekdayId}><SelectValue /></SelectTrigger>
                  <SelectContent>{weekdays.map(option => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}</SelectContent>
                </Select>
              </div> : null}
              <label>Time ({form.timeZone})
                <Input type="time" value={form.time} required onChange={event => change({ time: event.target.value })} />
              </label>
              <fieldset className="grid gap-1">
                <legend className="mb-1 text-sm font-semibold">Destinations</legend>
                {destinations.map(destination => (
                  <label className="backup-schedule-target" key={destination.value}>
                    <input type="checkbox" checked={form.destinations.includes(destination.value)}
                      disabled={destination.value === 'dropbox' && !dropboxConnected && !form.destinations.includes('dropbox')}
                      onChange={event => change({ destinations: event.target.checked
                        ? [...form.destinations, destination.value]
                        : form.destinations.filter(value => value !== destination.value) })} />
                    {destination.label}
                  </label>
                ))}
              </fieldset>
              <p className="muted text-sm">Keeps seven verified scheduled backups per destination. WhereHouse may briefly disconnect while creating a snapshot.</p>
            </>
          ) : null}
        </fieldset>
        <Button className="justify-self-start" type="submit" pending={saving}
          disabled={schedule.phase === 'running' || (form.frequency !== 'off' && !form.destinations.length)}>Save schedule</Button>
      </form>
      {schedule.phase === 'running' && <StatusMessage>Scheduled backup is running.</StatusMessage>}
      {schedule.nextRunAt && <p>Next run: {formatRun(schedule.nextRunAt, schedule.timeZone)} · {schedule.timeZone}</p>}
      {schedule.lastRunAt && <p>Last run: {formatRun(schedule.lastRunAt, schedule.timeZone)}</p>}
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
      {saved && <StatusMessage tone="success">Backup schedule saved.</StatusMessage>}
      {error && <StatusMessage tone="error">{error}</StatusMessage>}
    </section>
  )
}
