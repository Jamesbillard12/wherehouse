import { apiRequest } from '../client'

export type TransferStatus = 'pending' | 'completed' | 'cancelled'
export type TransferLocation = { kind: 'area' | 'zone' | 'container'; id: string }
export type TransferEntry = { kind: 'item' | 'container'; id: string }
export type TransferDraft = {
  source: TransferLocation
  destination: TransferLocation
  entries: TransferEntry[]
  notes: string
}
type TransferEntrySnapshot = TransferEntry & { name: string; code: string; quantity?: string | null; unit?: string | null }
type TransferActor = { id: string; name: string; client: string }

export type InventoryTransfer = {
  id: string
  workspace_id: string
  source: TransferLocation & { label: string }
  destination: TransferLocation & { label: string }
  contents: TransferEntrySnapshot[]
  carried_contents: (TransferEntrySnapshot & { source_label: string; destination_label: string })[]
  status: TransferStatus
  revision: number
  notes: string
  created_by: TransferActor
  closed_by: TransferActor | null
  created_at: string
  updated_at: string
  completed_at: string | null
  cancelled_at: string | null
}

function route(workspaceId: string) {
  return `/workspaces/${encodeURIComponent(workspaceId)}/transfers`
}

export function listTransfers(token: string, workspaceId: string, status: TransferStatus, offset = 0, limit = 25, baseUrl?: string) {
  const query = new URLSearchParams({ status, offset: String(offset), limit: String(limit) })
  return apiRequest<InventoryTransfer[]>(`${route(workspaceId)}?${query}`, { baseUrl, token })
}

export function getTransfer(token: string, workspaceId: string, id: string, baseUrl?: string) {
  return apiRequest<InventoryTransfer>(`${route(workspaceId)}/${encodeURIComponent(id)}`, { baseUrl, token })
}

export function createTransfer(token: string, workspaceId: string, body: TransferDraft & { operation_id: string }, baseUrl?: string) {
  return apiRequest<InventoryTransfer>(route(workspaceId), { baseUrl, token, method: 'POST', body })
}

export function editTransfer(token: string, workspaceId: string, id: string, body: TransferDraft & { revision: number }, baseUrl?: string) {
  return apiRequest<InventoryTransfer>(`${route(workspaceId)}/${encodeURIComponent(id)}`, { baseUrl, token, method: 'PUT', body })
}

export function closeTransfer(token: string, workspaceId: string, id: string, action: 'complete' | 'cancel', revision: number, baseUrl?: string) {
  return apiRequest<InventoryTransfer>(`${route(workspaceId)}/${encodeURIComponent(id)}/${action}`, {
    baseUrl, token, method: 'POST', body: { revision },
  })
}
