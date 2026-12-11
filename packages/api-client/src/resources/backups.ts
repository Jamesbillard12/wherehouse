import { apiRequest } from "../client";
import type { BackupStatus } from "../types";

export function getBackupStatus(token: string, baseUrl?: string) {
  return apiRequest<BackupStatus>("/backups/status", { baseUrl, token });
}

export function runRemoteBackup(
  token: string,
  provider: string,
  baseUrl?: string,
) {
  return apiRequest<{ key: string; size: number }>(
    `/backups/providers/${encodeURIComponent(provider)}/run`,
    {
      baseUrl,
      method: "POST",
      token,
      timeoutMs: 600_000,
    },
  );
}

export function connectDropbox(token: string, baseUrl?: string) {
  return apiRequest<{ authorization_url: string; mode: "code" | "redirect"; state: string }>(
    "/backups/providers/dropbox/connect",
    {
      baseUrl,
      method: "POST",
      token,
    },
  );
}

export function completeDropbox(token: string, state: string, code: string, baseUrl?: string) {
  return apiRequest<void>("/backups/providers/dropbox/complete", {
    baseUrl, token, method: "POST", body: { state, code },
  });
}

export function disconnectDropbox(token: string, baseUrl?: string) {
  return apiRequest<void>("/backups/providers/dropbox", {
    baseUrl,
    method: "DELETE",
    token,
  });
}

export type BackupScheduleDestination = "local" | "dropbox";

export type BackupHistoryEntry = { key: string; stored_at: string | null; size: number };

export function getBackupHistory(token: string, provider: BackupScheduleDestination) {
  return apiRequest<BackupHistoryEntry[]>(`/backups/history?provider=${provider}`, { token, timeoutMs: 90_000 });
}

export type BackupScheduleSettings = {
  frequency: "off" | "daily" | "weekly";
  time: string;
  timeZone: string;
  weekday: number;
  destinations: BackupScheduleDestination[];
  retentionCount?: number;
};

export type BackupSchedule = BackupScheduleSettings & {
  nextRunAt: string | null;
  lastRunAt: string | null;
  phase: "idle" | "running";
  dropboxNeedsApproval: boolean;
  results: Partial<Record<BackupScheduleDestination, { lastSuccessfulAt?: string; message?: string | null }>>;
};

export function getBackupSchedule(token: string, baseUrl?: string) {
  return apiRequest<BackupSchedule | null>("/system/backup-schedule", { baseUrl, token });
}

export function saveBackupSchedule(token: string, settings: BackupScheduleSettings, baseUrl?: string) {
  return apiRequest<BackupSchedule>("/system/backup-schedule", {
    baseUrl, token, method: "PUT", body: settings,
  });
}

export type RestoreBackup = {
  key: string;
  created_at: string;
  size: number;
};

export type BackupRestoreStatus = {
  phase: "idle" | "preparing" | "activating" | "completed" | "failed" | "recovery_required";
  operationId: string | null;
  updatedAt: string | null;
  message: string | null;
};

export function getBackupRestoreStatus(token: string, baseUrl?: string) {
  return apiRequest<BackupRestoreStatus>("/backups/restore/status", { baseUrl, token });
}

export function listRestoreBackups(token: string, provider: BackupScheduleDestination, baseUrl?: string) {
  return apiRequest<RestoreBackup[]>(`/backups/restore/options?provider=${provider}`, { baseUrl, token, timeoutMs: 90_000 });
}

export function startBackupRestore(
  token: string,
  body: { provider: BackupScheduleDestination; key: string; confirmation: string; operation_id: string },
  baseUrl?: string,
) {
  return apiRequest<BackupRestoreStatus>("/backups/restore", { baseUrl, token, method: "POST", body });
}
