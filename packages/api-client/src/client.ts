import { API_VERSION } from './types'

export type ApiOptions = Omit<RequestInit, 'body'> & {
  baseUrl?: string
  body?: unknown
  timeoutMs?: number
  token?: string
}

const REQUEST_TIMEOUT_MS = 15_000

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly detail?: unknown) {
    super(message)
    this.name = 'ApiError'
  }
}

export async function apiRequest<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const { baseUrl, body, headers, signal, timeoutMs = REQUEST_TIMEOUT_MS, token, ...requestOptions } = options
  const apiBase = baseUrl ? `${baseUrl.replace(/\/$/, '')}/api/${API_VERSION}` : `/api/${API_VERSION}`
  const controller = new AbortController()
  const abort = () => controller.abort()
  signal?.addEventListener('abort', abort, { once: true })
  const timeout = setTimeout(abort, timeoutMs)
  try {
    const response = await fetch(`${apiBase}${path}`, {
      ...requestOptions,
      signal: controller.signal,
      headers: {
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...headers,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    if (!response.ok) {
      const payload = (await response.json().catch(() => null)) as { detail?: unknown } | null
      const detail = payload?.detail
      const detailMessage = typeof detail === 'string' ? detail : detail && typeof detail === 'object' && 'message' in detail ? String(detail.message) : null
      throw new ApiError(detailMessage ?? `WhereHouse request failed (${response.status}).`, response.status, detail)
    }
    return response.status === 204 ? (undefined as T) : ((await response.json()) as T)
  } catch (reason) {
    if (controller.signal.aborted && !signal?.aborted) throw new Error('WhereHouse request timed out.')
    throw reason
  } finally {
    clearTimeout(timeout)
    signal?.removeEventListener('abort', abort)
  }
}
