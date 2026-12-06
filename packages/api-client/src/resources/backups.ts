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

export type BackupScheduleSettings = {
  frequency: "off" | "daily" | "weekly";
  time: string;
  timeZone: string;
  weekday: number;
  destinations: BackupScheduleDestination[];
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
