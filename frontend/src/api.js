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
    return { label: 'Recruiting', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35' }
  }
  if (s === 'ENROLLING_BY_INVITATION') {
    return { label: 'By Invitation', cls: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/35' }
  }
  if (s === 'ACTIVE_NOT_RECRUITING') {
    return { label: 'Active (Closed)', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/35' }
  }
  if (s === 'COMPLETED') {
    return { label: 'Completed', cls: 'bg-slate-500/15 text-slate-300 border-slate-500/30' }
  }
  return { label: status || 'Unknown', cls: 'bg-slate-500/15 text-slate-300 border-slate-500/30' }
}
