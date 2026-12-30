const RAW_BASE = (import.meta.env.VITE_API_URL || '').trim().replace(/\/$/, '')
// In local Vite dev mode, proxy handles /api automatically when VITE_API_URL is unset or localhost
const API_BASE =
  RAW_BASE && typeof window !== 'undefined' && RAW_BASE !== window.location.origin
    ? RAW_BASE
    : ''

async function requestJson(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  })
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    throw new Error(`API ${res.status}: ${text || res.statusText}`)
  }
  return res.json()
}

export const api = {
  health: () => requestJson('/api/health'),
  stats: () => requestJson('/api/stats'),
  evals: () => requestJson('/api/evals'),
  epidemiology: () => requestJson('/api/epidemiology'),
  drugs: () => requestJson('/api/drugs'),
  drugDetail: (name) => requestJson(`/api/drugs/${encodeURIComponent(name)}`),
  trialDetail: (nctId, zipCode = '') =>
    requestJson(`/api/trials/${encodeURIComponent(nctId)}${zipCode ? `?zip_code=${encodeURIComponent(zipCode)}` : ''}`),
  trialLive: (nctId) => requestJson(`/api/trials/${encodeURIComponent(nctId)}/live`),
  searchTrials: (params = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '' && v !== false) {
        qs.set(k, String(v))
      }
    })
    return requestJson(`/api/trials?${qs.toString()}`)
  },
  matchTrials: (profile) =>
    requestJson('/api/match', { method: 'POST', body: JSON.stringify(profile) }),
  ask: (payload) =>
    requestJson('/api/ask', { method: 'POST', body: JSON.stringify(payload) }),
  async askStream(payload, handlers = {}) {
    const res = await fetch(`${API_BASE}/api/ask/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    if (!res.ok || !res.body) {
      throw new Error(`Streaming failed (${res.status})`)
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })

      const parts = buffer.split('\n\n')
      buffer = parts.pop() || ''

      for (const block of parts) {
        const lines = block.split('\n')
        let event = 'message'
        let dataStr = ''
        for (const line of lines) {
          if (line.startsWith('event:')) event = line.slice(6).trim()
          if (line.startsWith('data:')) dataStr += line.slice(5).trim()
        }
        if (!dataStr) continue
        try {
          const parsed = JSON.parse(dataStr)
          if (event === 'meta' && handlers.onMeta) handlers.onMeta(parsed)
          if (event === 'token' && handlers.onToken) handlers.onToken(parsed.text || '')
          if (event === 'done' && handlers.onDone) handlers.onDone(parsed)
        } catch {
          // ignore malformed SSE chunk
        }
      }
    }
  },
}

export function statusMeta(status) {
  const s = (status || '').toUpperCase()
  if (s === 'RECRUITING') {
    return { label: 'Recruiting', cls: 'bg-[#eaf4ef] text-[#1f6f4a] border-[#b9dccb]' }
  }
  if (s === 'NOT_YET_RECRUITING') {
    return { label: 'Not yet recruiting', cls: 'bg-[#fbf3e3] text-[#8c5a13] border-[#e8cfa0]' }
  }
  if (s === 'ENROLLING_BY_INVITATION') {
    return { label: 'By invitation', cls: 'bg-[#e6f1f1] text-[#0d5c63] border-[#b6d6d8]' }
  }
  if (s === 'ACTIVE_NOT_RECRUITING') {
    return { label: 'Active, closed', cls: 'bg-[#fbf3e3] text-[#8c5a13] border-[#e8cfa0]' }
  }
  if (s === 'TERMINATED' || s === 'WITHDRAWN' || s === 'SUSPENDED' || s === 'REMOVED') {
    const nice = s.charAt(0) + s.slice(1).toLowerCase().replace(/_/g, ' ')
    return { label: nice, cls: 'bg-[#fbeef0] text-[#9c2f2f] border-[#e5bdbd]' }
  }
  if (s === 'COMPLETED') {
    return { label: 'Completed', cls: 'bg-[#f1efe9] text-[#43505c] border-[#dad6cc]' }
  }
  return { label: status || 'Unknown', cls: 'bg-[#f1efe9] text-[#43505c] border-[#dad6cc]' }
}

export function formatShortUtc(iso) {
  if (!iso) return ''
  try {
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return iso
    return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
  } catch {
    return iso
  }
}
