export const API_VERSION = 'v1'

export type AccessToken = {
  access_token: string
  token_type: 'bearer'
  expires_at: string | null
}

export type AuthUser = {
  id: string
  email: string
  display_name: string
}

export type WorkspaceAccess = {
  workspace_id: string
  role: 'owner' | 'borrower'
  /** @deprecated Use workspace_id. */
  household_id?: string
  /** @deprecated Use role. */
  relationship_type?: 'owner' | 'borrower'
}

export type MeResponse = {
  user: AuthUser
  authenticated_by: 'user_session' | 'device'
  device_id: string | null
  workspaces: WorkspaceAccess[]
  /** @deprecated Use workspaces. */
  households: WorkspaceAccess[]
}

export type Workspace = {
  id: string
  name: string
  workspace_type: 'household'
  created_at: string
  updated_at: string
}

/** @deprecated Household is the household-facing label for a household-type Workspace. */
export type Household = Omit<Workspace, 'workspace_type'> & {
  workspace_type?: 'household'
}
/** @deprecated Use WorkspaceAccess. */
export type HouseholdAccess = WorkspaceAccess

export type BackupDestinationStatus = {
  kind: 'local' | 'remote'
  provider: string
  display_name: string
  state: 'not_configured' | 'connected' | 'needs_attention' | 'unavailable'
  configured: boolean
  needs_attention: boolean
  last_successful_backup_at: string | null
  management: 'web' | 'cli'
  message: string | null
  capacity?: { total_bytes: number; used_bytes: number; free_bytes: number } | null
  shares_primary_filesystem?: boolean | null
}

export type BackupStatus = {
  scope: 'instance'
  overall: 'protected' | 'backup_due' | 'needs_attention' | 'no_backup_configured'
  destinations: BackupDestinationStatus[]
}

export type StorageHealth = {
  state: 'healthy' | 'low_space' | 'critical' | 'unavailable' | 'not_writable'
  mounted: boolean
  writable: boolean
  free_bytes: number | null
  total_bytes: number | null
  message: string
}

export type PrinterDiscovery = {
  devices: {
    id: string
    name: string
    connectionType: 'Usb' | 'Network'
    manufacturer: string | null
    model: string | null
  }[]
}

export type LabelFormat = 'standard' | 'compact'

export type LabelPrintResult = {
  status: 'queued' | 'offline' | 'not_configured' | 'unavailable' | 'uncertain' | 'conflict'
  job_id: string | null
  devices: string[]
  discovery_available: boolean
}

export type SystemStatus = {
  ready: boolean
  initialized: boolean
  instance_id: string | null
  hostname: string
  application_version: string
  schema_version: string | null
  image_version: string | null
  build_date: string | null
  device_model: string | null
  os_version: string
  storage: StorageHealth
  account_count: number
  workspace_count: number
  capabilities: { storageManagement: boolean; networkStorage: boolean }
}

export type StorageDevice = {
  id: string; model: string | null; vendor: string | null; capacityBytes: number
  connection: string | null; filesystem: string | null; filesystemUuid: string | null
  mountPoints: string[]; usage: { totalBytes: number; usedBytes: number; freeBytes: number } | null
  primary: boolean; selectable: boolean; unselectableReason: string | null
}

export type ApplianceStorageStatus = {
  schemaVersion: 1; primary: 'internal' | 'external'; filesystemUuid: string | null
  device?: { id: string } | null
  phase: 'healthy' | 'low_space' | 'critical' | 'preparing' | 'prepared' | 'migrating' | 'unavailable' | 'failed'
  message: string; devices: StorageDevice[]; mountPoint: string | null
  usage: { totalBytes: number; usedBytes: number; freeBytes: number; percentUsed: number } | null
  nas: {
    enabled: boolean; available: boolean; share: 'Shared'; username: string | null; server: string; address: string
    permissionError?: string; availabilityMessage?: string; quotaError?: string
    quota?: NasQuotaStatus
  }
}

export type NasQuotaStatus = {
  limitBytes: number | null; usedBytes: number; limitFiles: number | null; usedFiles: number
  maximumNewLimitGiB: number; reservedBytes: number
}

export type RemoteAdministrationStatus = {
  enabled: boolean
  authentication: 'public_key'
  keyFingerprint: string | null
}

export type UpdatePhase = 'idle' | 'checking' | 'available' | 'downloading' | 'verifying' |
  'backing_up' | 'installing' | 'migrating' | 'restarting' | 'validating' |
  'completed' | 'failed' | 'rolling_back' | 'health_check' | 'rollback'

export type ApplianceUpdateStatus = {
  currentVersion: string
  latestVersion: string | null
  targetVersion: string | null
  updateAvailable: boolean
  channel: 'stable'
  phase: UpdatePhase
  progress: number
  message: string
  releaseNotes?: string
  runtimeSize?: number
  publishedAt?: string
  lastCheckedAt: string | null
  errorCode: string | null
  errorMessage: string | null
  diagnosticDetail?: string | null
  rollbackPerformed: boolean
  applianceHealthy?: boolean | null
  backupStatus?: 'not_applicable' | 'in_progress' | 'succeeded' | 'failed' | 'unavailable'
  operationId?: string | null
  updaterVersion?: string
  serviceAvailable: boolean
}

export type AutomaticUpdatePolicy = {
  policy: 'off' | 'security' | 'all'
  securityClassificationAvailable: boolean
  message: string
}

export type Device = {
  id: string
  workspace_id: string
  /** @deprecated Use workspace_id. */
  household_id?: string
  user_id: string
  name: string
  device_type: 'phone' | 'tablet' | 'scanner' | 'browser' | 'other'
  last_seen_at: string | null
  is_active: boolean
  created_at: string
  revoked_at: string | null
}

export type PairingSession = {
  id: string
  token: string
  pairing_uri: string
  expires_at: string
}

export type PairingConsume = {
  token: string
  device_name: string
  device_type: Device['device_type']
}

export type PairingResult = AccessToken & {
  base_url: string
  device_id: string
  workspace_id: string
  /** @deprecated Use workspace_id. */
  household_id?: string
  instance_id: string
  instance_name: string
  user_id: string
}

export type Borrower = {
  id: string; workspace_id: string; display_name: string; email: string | null
  linked_user_id: string | null; access_type: 'managed' | 'self_service'
  created_at: string; updated_at: string
}

export type BorrowerInvitation = {
  id: string; borrower_profile_id: string; workspace_id: string; workspace_name: string
  borrower_name: string; invited_email: string; expires_at: string; invite_uri: string | null
}

export type InvitationClaimResult = AccessToken & {
  device_id: string; user_id: string; workspace_id: string
  borrower_profile_id: string; base_url: string
}

export type CheckoutStatus = 'active' | 'overdue' | 'history'
export type Checkout = {
  id: string; workspace_id: string; item_id: string; item_name: string
  borrower_profile_id: string; borrower_name: string
  borrower_access_type: 'managed' | 'self_service'; checked_out_at: string
  due_at: string | null; returned_at: string | null; checkout_notes: string | null
  return_notes: string | null; checked_out_by_user_id: string
  returned_by_user_id: string | null; created_at: string; updated_at: string; overdue: boolean
}

export type CheckoutSessionItem = {
  id: string; item_id: string; item_name: string; item_code: string
  image_path: string | null; manufacturer: string | null; model: string | null
  availability: 'available' | 'in_another_session' | 'checked_out'
  also_in_sessions: string[]; added_at: string
}

export type CheckoutSession = {
  id: string; workspace_id: string; actor_user_id: string; actor_name: string
  borrower_profile_id: string | null; borrower_name: string | null
  due_at: string | null; note: string | null
  status: 'active' | 'completed' | 'abandoned'; revision: number
  editable: boolean; items: CheckoutSessionItem[]
  created_at: string; updated_at: string
}

export type Area = {
  id: string
  workspace_id: string
  /** @deprecated Use workspace_id. */
  household_id?: string
  name: string
  icon: string
  description: string | null
  created_at: string
  updated_at: string
}

export type Zone = {
  id: string
  area_id: string
  name: string
  description: string | null
  created_at: string
  updated_at: string
}

export type ContainerType =
  | 'bin'
  | 'box'
  | 'shelf'
  | 'shelving_unit'
  | 'cabinet'
  | 'drawer'
  | 'toolbox'
  | 'bag'
  | 'case'
  | 'rack'
  | 'hook'
  | 'workbench'
  | 'other'

export type StorageContainer = {
  id: string
  area_id: string
  zone_id: string | null
  name: string
  code: string
  container_type: ContainerType
  identifier_type: 'none' | 'qr' | 'nfc' | 'both'
  description: string | null
  image_path: string | null
  is_movable: boolean
  is_out_of_space: boolean
  is_archived: boolean
  created_at: string
  updated_at: string
}

export type ContainerSearchResult = {
  container: StorageContainer
  resolved_path: string
}

export type ContainerPlacement = {
  id: string
  container_id: string
  parent_container_id: string
  relationship_type: 'in' | 'on' | 'under' | 'attached_to'
  position: number | null
  created_at: string
  updated_at: string
}

export type Item = {
  id: string
  workspace_id: string
  /** @deprecated Use workspace_id. */
  household_id?: string
  name: string
  code: string
  identifier_type: 'none' | 'qr' | 'nfc' | 'both'
  description: string | null
  quantity: string
  unit: string | null
  manufacturer: string | null
  model: string | null
  serial_number: string | null
  notes: string | null
  image_path: string | null
  is_archived: boolean
  created_at: string
  updated_at: string
}

export type ItemPlacement = {
  id: string
  item_id: string
  area_id: string | null
  zone_id: string | null
  container_id: string | null
  relationship_type: ContainerPlacement['relationship_type'] | null
  resolved_path?: string
  created_at: string
  updated_at: string
}

export type ItemSearchResult = {
  item: Item
  resolved_path: string | null
}

export type IdentifierTargetType = 'item' | 'container'
export type IdentifierMedium = 'qr' | 'nfc'

export type PhysicalIdentifier = {
  id: string
  workspace_id: string
  /** @deprecated Use workspace_id. */
  household_id?: string
  public_id: string
  target_type: IdentifierTargetType
  target_id: string
  medium: IdentifierMedium
  status: 'pending' | 'active' | 'revoked'
  payload_version: number
  payload: string
  created_at: string
  updated_at: string
}

export type IdentifierResolution = {
  identifier: PhysicalIdentifier
  item: Item | null
  container: StorageContainer | null
}
