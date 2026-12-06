import { apiRequest } from '../client'
import type { IdentifierMedium, IdentifierResolution, IdentifierTargetType, LabelFormat, LabelPrintResult, PhysicalIdentifier } from '../types'

export function createIdentifier(token: string, targetType: IdentifierTargetType, targetId: string, medium: IdentifierMedium): Promise<PhysicalIdentifier> {
  return apiRequest('/identifiers', { method: 'POST', token, body: { target_type: targetType, target_id: targetId, medium } })
}

export function resolveIdentifier(token: string, publicId: string): Promise<IdentifierResolution> {
  return apiRequest(`/identifiers/${encodeURIComponent(publicId)}/resolve`, { token })
}

export function activateIdentifier(token: string, identifierId: string): Promise<PhysicalIdentifier> {
  return apiRequest(`/identifiers/${encodeURIComponent(identifierId)}/activate`, { method: 'POST', token })
}

export function previewIdentifierLabel(
  token: string, workspaceId: string, publicId: string, format: LabelFormat = 'standard',
  signal?: AbortSignal,
): Promise<{ png: string | null }> {
  return apiRequest(`/workspaces/${encodeURIComponent(workspaceId)}/identifiers/${encodeURIComponent(publicId)}/print-preview?format=${format}`, { token, signal })
}

export function printIdentifierLabel(
  token: string, workspaceId: string, publicId: string, operationId: string,
  format: LabelFormat = 'standard',
): Promise<LabelPrintResult> {
  return apiRequest(`/workspaces/${encodeURIComponent(workspaceId)}/identifiers/${encodeURIComponent(publicId)}/print`, {
    method: 'POST',
    token,
    body: { operation_id: operationId, format },
  })
}

export function parseIdentifierPayload(value: string): { publicId: string; version: number } | null {
  const match = value.trim().match(/^wherehouse:\/\/identify\/v(\d+)\/(idn_[A-Za-z0-9_-]+)$/)
  if (!match) return null
  const version = Number(match[1])
  if (!Number.isSafeInteger(version)) return null
  return { version, publicId: match[2] }
}
