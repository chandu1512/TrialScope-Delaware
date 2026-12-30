import { useEffect, useState } from 'react'
import {
  X,
  ExternalLink,
  MapPin,
  RefreshCw,
  Bookmark,
  BookmarkCheck,
  Calendar,
  Building2,
  Users,
  CheckCircle2,
  AlertCircle,
} from 'lucide-react'
import { api, statusMeta } from '../api'

function cleanProtocolText(text) {
  return (text || '').replace(/\\([><=_*#[\]()-])/g, '$1')
}

export default function TrialDrawer({ nctId, zipCode, onClose, isSaved, onToggleSave }) {
  const [detail, setDetail] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [live, setLive] = useState(null)
  const [liveLoading, setLiveLoading] = useState(false)
  const [activeSubTab, setActiveSubTab] = useState('overview')

  useEffect(() => {
    if (!nctId) return
    let cancelled = false
    setLoading(true)
    setError('')
    setLive(null)
    setActiveSubTab('overview')
    api
      .trialDetail(nctId, zipCode)
      .then((d) => {
        if (!cancelled) setDetail(d)
      })
      .catch((e) => {
        if (!cancelled) setError(e.message)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [nctId, zipCode])

  const checkLive = async () => {
    setLiveLoading(true)
    try {
      const res = await api.trialLive(nctId)
      setLive(res)
    } catch (e) {
      setLive({ error: e.message })
    } finally {
      setLiveLoading(false)
    }
  }

  if (!nctId) return null
  const st = statusMeta(live?.overall_status || detail?.status)

  return (
    <div className="fixed inset-0 z-50 flex justify-end no-print">
      <div className="absolute inset-0 bg-[#182026]/30 backdrop-blur-[1px]" onClick={onClose} />
      <aside
        className="relative z-10 w-full max-w-2xl h-full overflow-y-auto border-l animate-slide-in flex flex-col"
        style={{ background: 'var(--bg-surface)', borderColor: 'var(--border-strong)', boxShadow: '-4px 0 24px rgba(24,32,38,0.08)' }}
      >
        {/* Header */}
        <div
          className="sticky top-0 z-20 px-6 py-4 border-b flex items-start justify-between gap-4"
          style={{ background: 'rgba(255,255,255,0.97)', backdropFilter: 'blur(6px)', borderColor: 'var(--border)' }}
        >
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 mb-1.5">
              <span className="mono text-[11px] font-medium px-2 py-0.5 rounded bg-[#e6f1f1] text-[#0d5c63] border border-[#b6d6d8]">
                {nctId}
              </span>
              <span className={`text-[11px] font-medium px-2 py-0.5 rounded border ${st.cls}`}>
                {st.label}
              </span>
              {detail?.phase && (
                <span className="text-[11px] px-2 py-0.5 rounded bg-[#f1efe9] text-[#43505c] border border-[#e3e0d8]">
                  {detail.phase}
                </span>
              )}
              {detail?.has_de_site && (
                <span className="text-[11px] px-2 py-0.5 rounded bg-[#eaf4ef] text-[#1f6f4a] border border-[#b9dccb]">
                  Delaware site
                </span>
              )}
            </div>
            <h2 className="font-editorial text-[19px] font-semibold text-[#182026] leading-snug">
              {detail?.title || 'Loading study protocol...'}
            </h2>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {detail && (
              <button
                onClick={() => onToggleSave(detail)}
                title={isSaved ? 'Remove from saved trials' : 'Save trial'}
                className="p-2 rounded-md border transition cursor-pointer hover:bg-[#f1efe9]"
                style={{ borderColor: 'var(--border-strong)', color: isSaved ? '#0d5c63' : '#5a6672' }}
              >
                {isSaved ? <BookmarkCheck className="w-4 h-4" /> : <Bookmark className="w-4 h-4" />}
              </button>
            )}
            <button
              onClick={onClose}
              className="p-2 rounded-md border transition cursor-pointer hover:bg-[#f1efe9] text-[#5a6672]"
              style={{ borderColor: 'var(--border-strong)' }}
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="p-6 flex-1 space-y-5">
          {loading && <div className="text-sm text-[#66727f] py-12 text-center">Loading study details...</div>}
          {error && (
            <div className="text-sm text-[#9c2f2f] bg-[#fbeef0] border border-[#e5bdbd] rounded-md p-3">
              {error}
            </div>
          )}

          {detail && !loading && (
            <>
              <div className="flex flex-wrap items-center gap-2.5">
                <a
                  href={detail.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 text-[12px] font-medium px-3.5 py-2 rounded-md bg-[#0d5c63] hover:bg-[#09454b] text-white transition"
                >
                  View on ClinicalTrials.gov <ExternalLink className="w-3.5 h-3.5" />
                </a>
                <button
                  onClick={checkLive}
                  disabled={liveLoading}
                  className="inline-flex items-center gap-1.5 text-[12px] font-medium px-3.5 py-2 rounded-md border transition cursor-pointer hover:bg-[#f1efe9] disabled:opacity-50"
                  style={{ borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
                >
                  <RefreshCw className={`w-3.5 h-3.5 text-[#0d5c63] ${liveLoading ? 'animate-spin' : ''}`} />
                  Refresh live status & contacts
                </button>
              </div>

              {live && (
                <div
                  className="rounded-md p-3.5 border text-xs space-y-2"
                  style={{
                    background: live.error ? 'var(--brick-soft)' : 'var(--sage-soft)',
                    borderColor: live.error ? 'var(--brick-border)' : 'var(--sage-border)',
                  }}
                >
                  {live.error ? (
                    <div className="flex items-center gap-2 text-[#9c2f2f]">
                      <AlertCircle className="w-4 h-4 shrink-0" /> {live.error}
                    </div>
                  ) : (
                    <>
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-1.5 text-[#1f6f4a] font-semibold">
                          <CheckCircle2 className="w-4 h-4" /> Checked live on ClinicalTrials.gov
                        </span>
                        <span className="mono text-[#43505c]">Updated {live.last_update_post_date || 'N/A'}</span>
                      </div>
                      {live.central_contacts?.length > 0 && (
                        <div className="text-[#182026] space-y-1">
                          <div className="text-[#43505c] font-medium">Central study contacts:</div>
                          {live.central_contacts.map((c, i) => (
                            <div key={i} className="mono text-[11px]">
                              {c.name} {c.phone ? `· ${c.phone}` : ''} {c.email ? `· ${c.email}` : ''}
                            </div>
                          ))}
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* Sub-tabs */}
              <div className="flex gap-2 border-b" style={{ borderColor: 'var(--border)' }}>
                {[
                  { id: 'overview', label: 'Summary' },
                  { id: 'eligibility', label: 'Eligibility' },
                  { id: 'sites', label: `Locations (${detail.sites?.length || 0})` },
                  { id: 'research', label: 'Outcomes & literature' },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    onClick={() => setActiveSubTab(tab.id)}
                    className={`px-2.5 py-2 text-[12px] border-b-2 transition cursor-pointer ${
                      activeSubTab === tab.id
                        ? 'border-[#0d5c63] text-[#182026] font-semibold'
                        : 'border-transparent text-[#66727f] hover:text-[#182026] font-medium'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              {activeSubTab === 'overview' && (
                <div className="space-y-5">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div className="rounded-md p-3 border" style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}>
                      <div className="text-[11px] text-[#66727f] flex items-center gap-1"><Building2 className="w-3 h-3" /> Sponsor</div>
                      <div className="text-[12px] font-medium text-[#182026] mt-1 leading-snug">{detail.sponsor || 'N/A'}</div>
                    </div>
                    <div className="rounded-md p-3 border" style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}>
                      <div className="text-[11px] text-[#66727f] flex items-center gap-1"><Users className="w-3 h-3" /> Target enrollment</div>
                      <div className="text-[13px] font-medium text-[#182026] mt-1 mono">{detail.enrollment?.toLocaleString() || 'N/A'}</div>
                    </div>
                    <div className="rounded-md p-3 border" style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}>
                      <div className="text-[11px] text-[#66727f] flex items-center gap-1"><Calendar className="w-3 h-3" /> Last updated</div>
                      <div className="text-[13px] font-medium text-[#182026] mt-1 mono">{detail.last_updated || 'N/A'}</div>
                    </div>
                  </div>

                  {detail.why_stopped && (
                    <div className="rounded-md p-3 border text-xs leading-relaxed" style={{ background: 'var(--brick-soft)', borderColor: 'var(--brick-border)', color: '#7a2323' }}>
                      <span className="font-semibold">Why stopped:</span> {detail.why_stopped}
                    </div>
                  )}

                  {detail.central_contacts?.length > 0 && (
                    <div className="rounded-md p-3 border text-xs space-y-1" style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}>
                      <div className="text-[11px] font-semibold text-[#43505c]">Central study contacts</div>
                      {detail.central_contacts.map((c, i) => (
                        <div key={i} className="mono text-[11px] text-[#182026]">
                          {c.name || 'Study contact'}{c.phone ? ` · ${c.phone}` : ''}{c.email ? ` · ${c.email}` : ''}
                        </div>
                      ))}
                    </div>
                  )}

                  {detail.biomarkers?.length > 0 && (
                    <div>
                      <h4 className="text-[12px] font-semibold text-[#182026] mb-1.5">Markers & targets mentioned</h4>
                      <div className="flex flex-wrap gap-1.5">
                        {detail.biomarkers.map((b) => (
                          <span key={b} className="mono text-[11px] px-2 py-0.5 rounded bg-[#eef0f7] text-[#394878] border border-[#c9d0e4]">
                            {b}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  <div>
                    <h4 className="text-[12px] font-semibold text-[#182026] mb-1.5">Study summary</h4>
                    <p className="text-[14px] text-[#33414d] leading-relaxed whitespace-pre-line">
                      {detail.summary || 'No summary provided by the sponsor.'}
                    </p>
                  </div>

                  {detail.interventions?.length > 0 && (
                    <div>
                      <h4 className="text-[12px] font-semibold text-[#182026] mb-2">Treatments & interventions</h4>
                      <div className="divide-y rounded-md border" style={{ borderColor: 'var(--border)' }}>
                        {detail.interventions.map((iv, i) => (
                          <div key={i} className="p-3 text-xs">
                            <div className="font-semibold text-[#182026]">
                              {iv.name} <span className="text-[#66727f] font-normal">· {iv.type}</span>
                            </div>
                            {iv.description && <p className="text-[#43505c] mt-1 leading-relaxed">{iv.description}</p>}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {activeSubTab === 'eligibility' && (
                <div className="space-y-4">
                  <div className="flex flex-wrap gap-2 text-xs">
                    <span className="px-2.5 py-1 rounded bg-[#f1efe9] border border-[#e3e0d8] text-[#182026]">
                      Ages: <strong className="mono">{detail.min_age || 'Any'} – {detail.max_age || 'Any'}</strong>
                    </span>
                    <span className="px-2.5 py-1 rounded bg-[#f1efe9] border border-[#e3e0d8] text-[#182026]">
                      Sex: <strong className="mono">{detail.sex || 'ALL'}</strong>
                    </span>
                    <span className="px-2.5 py-1 rounded bg-[#f1efe9] border border-[#e3e0d8] text-[#182026]">
                      Healthy volunteers: <strong>{detail.healthy_volunteers ? 'Yes' : 'No'}</strong>
                    </span>
                  </div>

                  {detail.inclusion_text && (
                    <div className="rounded-md p-4 border" style={{ background: 'var(--sage-soft)', borderColor: 'var(--sage-border)' }}>
                      <div className="text-[12px] font-semibold text-[#1f6f4a] mb-2">Inclusion criteria</div>
                      <pre className="text-[12.5px] text-[#182026] whitespace-pre-wrap font-sans leading-relaxed">
                        {cleanProtocolText(detail.inclusion_text)}
                      </pre>
                    </div>
                  )}
                  {detail.exclusion_text && (
                    <div className="rounded-md p-4 border" style={{ background: 'var(--ochre-soft)', borderColor: 'var(--ochre-border)' }}>
                      <div className="text-[12px] font-semibold text-[#8c5a13] mb-2">Exclusion criteria</div>
                      <pre className="text-[12.5px] text-[#182026] whitespace-pre-wrap font-sans leading-relaxed">
                        {cleanProtocolText(detail.exclusion_text)}
                      </pre>
                    </div>
                  )}
                </div>
              )}

              {activeSubTab === 'sites' && (
                <div className="divide-y rounded-md border" style={{ borderColor: 'var(--border)' }}>
                  {detail.sites?.map((s, i) => {
                    const rawFac = (s.facility || 'Clinical site').trim()
                    const displayFac = /^https?:\/\/|^www\./i.test(rawFac) ? 'Multiple / Remote Sites' : rawFac
                    const stRaw = (s.status || '').toUpperCase()
                    const stLabel = stRaw ? stRaw.replace(/_/g, ' ').toLowerCase() : ''
                    const stColor =
                      stRaw === 'RECRUITING'
                        ? 'text-[#1f6f4a] font-medium'
                        : stRaw === 'NOT_YET_RECRUITING'
                        ? 'text-[#8c5a13] font-medium'
                        : 'text-[#9c2f2f]'
                    return (
                    <div
                      key={i}
                      className="p-3 flex items-start justify-between gap-3 text-xs"
                      style={{ background: s.state === 'Delaware' ? '#f4faf7' : '#ffffff' }}
                    >
                      <div>
                        <div className="font-semibold text-[#182026] flex items-center gap-1.5">
                          <MapPin className={`w-3.5 h-3.5 shrink-0 ${s.state === 'Delaware' ? 'text-[#1f6f4a]' : 'text-[#66727f]'}`} />
                          {displayFac}
                        </div>
                        <div className="text-[#5a6672] mt-0.5 pl-5">
                          {s.city}, {s.state} {s.zip} {s.county ? `· ${s.county} County` : ''}
                        </div>
                      </div>
                      <div className="text-right shrink-0">
                        {s.distance_miles !== null && s.distance_miles !== undefined && (
                          <div className="mono text-[#0d5c63] font-medium">{s.distance_miles} mi</div>
                        )}
                        {stLabel && <div className={`text-[11px] mt-0.5 ${stColor}`}>{stLabel}</div>}
                      </div>
                    </div>
                    )
                  })}
                </div>
              )}

              {activeSubTab === 'research' && (
                <div className="space-y-5">
                  {detail.primary_outcomes?.length > 0 && (
                    <div>
                      <h4 className="text-[12px] font-semibold text-[#182026] mb-2">Primary outcome measures</h4>
                      <div className="divide-y rounded-md border" style={{ borderColor: 'var(--border)' }}>
                        {detail.primary_outcomes.map((o, i) => (
                          <div key={i} className="p-3 text-xs">
                            <div className="font-medium text-[#182026] leading-snug">{o.measure}</div>
                            {o.timeFrame && <div className="text-[#66727f] mt-1">Time frame: {o.timeFrame}</div>}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {detail.related_pubmed?.length > 0 && (
                    <div>
                      <h4 className="text-[12px] font-semibold text-[#182026] mb-2">Related PubMed literature</h4>
                      <div className="space-y-2">
                        {detail.related_pubmed.map((p) => (
                          <a
                            key={p.pmid}
                            href={p.pubmed_url}
                            target="_blank"
                            rel="noreferrer"
                            className="block rounded-md p-3 border transition hover:border-[#394878] text-xs"
                            style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}
                          >
                            <div className="font-medium text-[#182026] leading-snug">{p.title}</div>
                            <div className="text-[#66727f] mt-1 mono text-[11px]">
                              PMID {p.pmid} · {p.journal} · {p.publication_date}
                            </div>
                          </a>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </aside>
    </div>
  )
}
