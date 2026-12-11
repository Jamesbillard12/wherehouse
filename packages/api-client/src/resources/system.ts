import { apiRequest } from '../client'
import type { ApplianceStorageStatus, ApplianceUpdateStatus, AutomaticUpdatePolicy, NasQuotaStatus, PrinterDiscovery, RemoteAdministrationStatus, SystemStatus } from '../types'

export function getSystemStatus(baseUrl?: string): Promise<SystemStatus> {
  return apiRequest('/system/status', { baseUrl })
}

export function discoverPrinters(token: string, baseUrl?: string) {
  return apiRequest<PrinterDiscovery>('/system/printers/discovery', { baseUrl, token })
}

export function getUpdateStatus(token: string, baseUrl?: string) {
  return apiRequest<ApplianceUpdateStatus>('/system/update', { baseUrl, token })
}

export function checkForUpdate(token: string, baseUrl?: string) {
  return apiRequest<ApplianceUpdateStatus>('/system/update/check', {
    baseUrl, token, method: 'POST',
  })
}

export function installUpdate(token: string, baseUrl?: string) {
  return apiRequest<ApplianceUpdateStatus>('/system/update/install', {
    baseUrl, token, method: 'POST',
  })
}

export type PostgresUpdateStatus =
  | { phase: 'unsupported'; message: string }
  | {
      phase: 'idle' | 'checking' | 'available' | 'downloading' | 'backing_up' | 'installing'
        | 'rolling_back' | 'completed' | 'failed' | 'rolled_back' | 'recovery_required'
      message: string
      currentVersion: string | null
      availableVersion: string | null
      targetVersion: string | null
      backupKey: string | null
      updatedAt: string | null
    }

export function getPostgresUpdate(token: string) {
  return apiRequest<PostgresUpdateStatus>('/system/postgresql-update', { token })
}

export function checkPostgresUpdate(token: string) {
  return apiRequest<PostgresUpdateStatus>('/system/postgresql-update/check', { token, method: 'POST' })
}

export function installPostgresUpdate(token: string, version: string) {
  return apiRequest<PostgresUpdateStatus>('/system/postgresql-update/install', {
    token, method: 'POST', body: { version },
  })
}

export function getAutomaticUpdatePolicy(token: string, baseUrl?: string) {
  return apiRequest<AutomaticUpdatePolicy>('/system/update/policy', { baseUrl, token })
}

export function setAutomaticUpdatePolicy(token: string, policy: AutomaticUpdatePolicy['policy'], baseUrl?: string) {
  return apiRequest<AutomaticUpdatePolicy>('/system/update/policy', {
    baseUrl, token, method: 'PUT', body: { policy },
  })
}

export function getStorageStatus(token: string, baseUrl?: string) {
  return apiRequest<ApplianceStorageStatus>('/system/storage', { baseUrl, token })
}

export type PrinterOptions = {
  selectedId: string | null
  discoveryAvailable: boolean
  printers: { id: string; name: string; connectionType: 'Usb' | 'Network'; configured: boolean }[]
}

export function getPrinterOptions(token: string) {
  return apiRequest<PrinterOptions>('/system/printers/options', { token, timeoutMs: 22_000 })
}

export function selectLabelPrinter(token: string, printerId: string) {
  return apiRequest<{ selectedId: string }>('/system/printers/selection', {
    method: 'PUT', token, body: { printer_id: printerId }, timeoutMs: 22_000,
  })
}

export function setupExternalStorage(
  token: string, deviceId: string, options: { confirmation: string } | { filesystem_uuid: string },
) {
  return apiRequest<{ accepted: boolean }>('/system/storage/setup', {
    method: 'POST', token, body: { device_id: deviceId, ...options },
  })
}

export function prepareStorage(token: string, deviceId: string, confirmation: string, baseUrl?: string) {
  return apiRequest<ApplianceStorageStatus>('/system/storage/prepare', { baseUrl, token, method: 'POST',
    body: { device_id: deviceId, expected_device_id: deviceId, confirmation } })
}

export function migrateStorage(token: string, filesystemUuid: string, baseUrl?: string) {
  return apiRequest<ApplianceStorageStatus>('/system/storage/migrate', { baseUrl, token, method: 'POST',
    body: { filesystem_uuid: filesystemUuid } })
}

export function enableNetworkStorage(token: string, username: string, password: string, baseUrl?: string) {
  return apiRequest<ApplianceStorageStatus>('/system/nas/enable', { baseUrl, token, method: 'POST',
    body: { username, password } })
}

export function disableNetworkStorage(token: string, baseUrl?: string) {
  return apiRequest<ApplianceStorageStatus>('/system/nas/disable', { baseUrl, token, method: 'POST' })
}

export function setNetworkStorageQuota(token: string, limitGiB: number) {
  return apiRequest<NasQuotaStatus>('/system/nas/quota', { token, method: 'PUT', body: { limitGiB } })
}

export function getRemoteAdministrationStatus(token: string, baseUrl?: string) {
  return apiRequest<RemoteAdministrationStatus>('/system/remote-administration', { baseUrl, token })
}

export function enableRemoteAdministration(token: string, publicKey: string, baseUrl?: string) {
  return apiRequest<RemoteAdministrationStatus>('/system/remote-administration/enable', {
    baseUrl, token, method: 'POST', body: { public_key: publicKey },
  })
}

export function disableRemoteAdministration(token: string, baseUrl?: string) {
  return apiRequest<RemoteAdministrationStatus>('/system/remote-administration/disable', {
    baseUrl, token, method: 'POST',
  })
}
