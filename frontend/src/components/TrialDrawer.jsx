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
  FlaskConical,
  CheckCircle2,
  AlertCircle,
  BookOpen,
} from 'lucide-react'
import { api, statusMeta } from '../api'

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
      <div className="absolute inset-0 bg-black/65 backdrop-blur-xs" onClick={onClose} />
      <aside
        className="relative z-10 w-full max-w-2xl h-full overflow-y-auto border-l animate-slide-in flex flex-col"
        style={{ background: 'var(--bg-secondary)', borderColor: 'var(--border)' }}
      >
        {/* Sticky Header */}
        <div
          className="sticky top-0 z-20 px-6 py-4 border-b flex items-start justify-between gap-4"
          style={{ background: 'rgba(12, 20, 36, 0.96)', backdropFilter: 'blur(8px)', borderColor: 'var(--border)' }}
        >
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 mb-1.5">
              <span className="mono text-xs font-semibold px-2 py-0.5 rounded bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                {nctId}
              </span>
              <span className={`text-xs font-medium px-2 py-0.5 rounded border ${st.cls}`}>
                {st.label}
              </span>
              {detail?.phase && (
                <span className="text-xs px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                  {detail.phase}
                </span>
              )}
              {detail?.has_de_site && (
                <span className="text-xs px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
                  Delaware Site
                </span>
              )}
            </div>
            <h2 className="text-base font-semibold text-slate-100 leading-snug">
              {detail?.title || 'Loading clinical trial...'}
            </h2>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            {detail && (
              <button
                onClick={() => onToggleSave(detail)}
                title={isSaved ? 'Remove from shortlist' : 'Save to shortlist'}
                className="p-2 rounded-lg border border-slate-700/80 hover:border-cyan-500/50 text-slate-300 hover:text-cyan-300 transition cursor-pointer"
              >
                {isSaved ? <BookmarkCheck className="w-4 h-4 text-cyan-300" /> : <Bookmark className="w-4 h-4" />}
              </button>
            )}
            <button
              onClick={onClose}
              className="p-2 rounded-lg border border-slate-700/80 hover:border-slate-500 text-slate-400 hover:text-white transition cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="p-6 flex-1 space-y-5">
          {loading && <div className="text-sm text-slate-400 py-10 text-center">Loading protocol details...</div>}
          {error && <div className="text-sm text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-lg p-3">{error}</div>}

          {detail && !loading && (
            <>
              {/* Action bar */}
              <div className="flex flex-wrap items-center gap-2">
                <a
                  href={detail.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white transition"
                >
                  Open on ClinicalTrials.gov <ExternalLink className="w-3.5 h-3.5" />
                </a>
                <button
                  onClick={checkLive}
                  disabled={liveLoading}
                  className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg border border-slate-700 hover:border-cyan-500/50 text-slate-200 transition cursor-pointer disabled:opacity-50"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${liveLoading ? 'animate-spin' : ''}`} />
                  Check Live Status & Contacts
                </button>
              </div>

              {/* Live CT.gov panel */}
              {live && (
                <div className="rounded-xl p-3.5 border text-xs space-y-2" style={{ background: 'var(--bg-card)', borderColor: live.error ? 'rgba(251,113,133,0.4)' : 'rgba(52,211,153,0.35)' }}>
                  {live.error ? (
                    <div className="flex items-center gap-2 text-rose-300">
                      <AlertCircle className="w-4 h-4 shrink-0" /> {live.error}
                    </div>
                  ) : (
                    <>
                      <div className="flex items-center justify-between">
                        <span className="inline-flex items-center gap-1.5 text-emerald-300 font-semibold">
                          <CheckCircle2 className="w-4 h-4" /> Live ClinicalTrials.gov v2 Verified
                        </span>
                        <span className="mono text-slate-400">Updated: {live.last_update_post_date || 'N/A'}</span>
                      </div>
                      {live.central_contacts?.length > 0 && (
                        <div className="text-slate-300 space-y-1">
                          <div className="text-slate-400 font-medium">Central Study Contacts:</div>
                          {live.central_contacts.map((c, i) => (
                            <div key={i} className="mono text-[11px]">
                              {c.name} {c.phone ? `· ${c.phone}` : ''} {c.email ? `· ${c.email}` : ''}
                            </div>
                          ))}
                        </div>
                      )}
                      {live.has_results && (
                        <div className="text-cyan-300">Posted study results are available on ClinicalTrials.gov.</div>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* Sub-tabs */}
              <div className="flex gap-1 border-b" style={{ borderColor: 'var(--border)' }}>
                {[
                  { id: 'overview', label: 'Overview' },
                  { id: 'eligibility', label: 'Eligibility' },
                  { id: 'sites', label: `Sites (${detail.sites?.length || 0})` },
                  { id: 'research', label: 'Outcomes & Research' },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    onClick={() => setActiveSubTab(tab.id)}
                    className={`px-3 py-2 text-xs font-medium border-b-2 transition cursor-pointer ${
                      activeSubTab === tab.id
                        ? 'border-cyan-400 text-cyan-300'
                        : 'border-transparent text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              {activeSubTab === 'overview' && (
                <div className="space-y-4">
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                    <div className="rounded-lg p-3 border" style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}>
                      <div className="text-[11px] text-slate-400 flex items-center gap-1"><Building2 className="w-3 h-3" /> Sponsor</div>
                      <div className="text-xs font-medium text-slate-100 mt-1 line-clamp-2">{detail.sponsor || 'N/A'}</div>
                    </div>
                    <div className="rounded-lg p-3 border" style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}>
                      <div className="text-[11px] text-slate-400 flex items-center gap-1"><Users className="w-3 h-3" /> Enrollment</div>
                      <div className="text-xs font-medium text-slate-100 mt-1 mono">{detail.enrollment?.toLocaleString() || 'N/A'}</div>
                    </div>
                    <div className="rounded-lg p-3 border" style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}>
                      <div className="text-[11px] text-slate-400 flex items-center gap-1"><Calendar className="w-3 h-3" /> Last Updated</div>
                      <div className="text-xs font-medium text-slate-100 mt-1 mono">{detail.last_updated || 'N/A'}</div>
                    </div>
                  </div>

                  {detail.biomarkers?.length > 0 && (
                    <div>
                      <div className="text-xs font-semibold text-slate-300 mb-1.5">Detected Biomarkers & Targets</div>
                      <div className="flex flex-wrap gap-1.5">
                        {detail.biomarkers.map((b) => (
                          <span key={b} className="mono text-[11px] px-2 py-0.5 rounded bg-violet-500/15 text-violet-300 border border-violet-500/30">
                            {b}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  <div>
                    <div className="text-xs font-semibold text-slate-300 mb-1.5">Brief Summary</div>
                    <p className="text-sm text-slate-300 leading-relaxed whitespace-pre-line">
                      {detail.summary || 'No summary provided.'}
                    </p>
                  </div>

                  {detail.interventions?.length > 0 && (
                    <div>
                      <div className="text-xs font-semibold text-slate-300 mb-2 flex items-center gap-1.5">
                        <FlaskConical className="w-3.5 h-3.5 text-cyan-400" /> Interventions
                      </div>
                      <div className="space-y-2">
                        {detail.interventions.map((iv, i) => (
                          <div key={i} className="rounded-lg p-3 border text-xs" style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}>
                            <div className="font-semibold text-slate-100">
                              {iv.name} <span className="text-slate-400 font-normal">· {iv.type}</span>
                            </div>
                            {iv.description && <p className="text-slate-400 mt-1 leading-relaxed">{iv.description}</p>}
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
                    <span className="px-2.5 py-1 rounded-md bg-slate-800 border border-slate-700 text-slate-200">
                      Age: <strong className="mono">{detail.min_age || 'Any'} – {detail.max_age || 'Any'}</strong>
                    </span>
                    <span className="px-2.5 py-1 rounded-md bg-slate-800 border border-slate-700 text-slate-200">
                      Sex: <strong className="mono">{detail.sex || 'ALL'}</strong>
                    </span>
                    <span className="px-2.5 py-1 rounded-md bg-slate-800 border border-slate-700 text-slate-200">
                      Healthy Volunteers: <strong>{detail.healthy_volunteers ? 'Yes' : 'No'}</strong>
                    </span>
                  </div>

                  {detail.inclusion_text && (
                    <div className="rounded-xl p-4 border border-emerald-500/25 bg-emerald-500/5">
                      <div className="text-xs font-semibold text-emerald-300 uppercase tracking-wider mb-2">Inclusion Criteria</div>
                      <pre className="text-xs text-slate-200 whitespace-pre-wrap font-sans leading-relaxed">{detail.inclusion_text.replace(/\\([><=_*#[\]()-])/g, '$1')}</pre>
                    </div>
                  )}
                  {detail.exclusion_text && (
                    <div className="rounded-xl p-4 border border-amber-500/25 bg-amber-500/5">
                      <div className="text-xs font-semibold text-amber-300 uppercase tracking-wider mb-2">Exclusion Criteria</div>
                      <pre className="text-xs text-slate-200 whitespace-pre-wrap font-sans leading-relaxed">{detail.exclusion_text.replace(/\\([><=_*#[\]()-])/g, '$1')}</pre>
                    </div>
                  )}
                </div>
              )}

              {activeSubTab === 'sites' && (
                <div className="space-y-2">
                  {detail.sites?.map((s, i) => (
                    <div
                      key={i}
                      className="rounded-lg p-3 border flex items-start justify-between gap-3 text-xs"
                      style={{ background: 'var(--bg-card)', borderColor: s.state === 'Delaware' ? 'rgba(52,211,153,0.35)' : 'var(--border)' }}
                    >
                      <div>
                        <div className="font-semibold text-slate-100 flex items-center gap-1.5">
                          <MapPin className={`w-3.5 h-3.5 shrink-0 ${s.state === 'Delaware' ? 'text-emerald-400' : 'text-slate-400'}`} />
                          {s.facility || 'Clinical Site'}
                        </div>
                        <div className="text-slate-400 mt-0.5 pl-5">
                          {s.city}, {s.state} {s.zip} {s.county ? `· ${s.county} County` : ''}
                        </div>
                      </div>
                      <div className="text-right shrink-0">
                        {s.distance_miles !== null && s.distance_miles !== undefined && (
                          <div className="mono text-cyan-300 font-semibold">{s.distance_miles} mi</div>
                        )}
                        {s.status && <div className="text-[11px] text-slate-400 mt-0.5">{s.status.replace(/_/g, ' ')}</div>}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {activeSubTab === 'research' && (
                <div className="space-y-4">
                  {detail.primary_outcomes?.length > 0 && (
                    <div>
                      <div className="text-xs font-semibold text-slate-300 mb-2">Primary Outcome Measures</div>
                      <div className="space-y-2">
                        {detail.primary_outcomes.map((o, i) => (
                          <div key={i} className="rounded-lg p-3 border text-xs" style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}>
                            <div className="font-medium text-slate-100">{o.measure}</div>
                            {o.timeFrame && <div className="text-slate-400 mt-1">Time frame: {o.timeFrame}</div>}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {detail.related_pubmed?.length > 0 && (
                    <div>
                      <div className="text-xs font-semibold text-slate-300 mb-2 flex items-center gap-1.5">
                        <BookOpen className="w-3.5 h-3.5 text-violet-400" /> Related PubMed Research
                      </div>
                      <div className="space-y-2">
                        {detail.related_pubmed.map((p) => (
                          <a
                            key={p.pmid}
                            href={p.pubmed_url}
                            target="_blank"
                            rel="noreferrer"
                            className="block rounded-lg p-3 border hover:border-violet-500/40 transition text-xs"
                            style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}
                          >
                            <div className="font-medium text-slate-100 leading-snug">{p.title}</div>
                            <div className="text-slate-400 mt-1 mono text-[11px]">
                              PMID:{p.pmid} · {p.journal} · {p.publication_date}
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
