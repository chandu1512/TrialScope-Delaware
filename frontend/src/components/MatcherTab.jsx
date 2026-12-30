import { useState } from 'react'
import {
  CheckCircle2,
  AlertTriangle,
  HelpCircle,
  Printer,
  Bookmark,
  BookmarkCheck,
  MapPin,
  ExternalLink,
} from 'lucide-react'
import { api, formatShortUtc, statusMeta } from '../api'

const CANCER_OPTIONS = [
  'Breast', 'Lung', 'Colorectal', 'Prostate', 'Melanoma',
  'Pancreatic', 'Ovarian', 'Leukemia', 'Lymphoma', 'Bladder',
  'Kidney', 'Liver', 'Brain', 'Head & Neck', 'Thyroid', 'Endometrial', 'Gastric',
]

const BIOMARKER_OPTIONS = [
  'TNBC', 'HER2+', 'HR+/ER+', 'BRCA1/2', 'EGFR', 'KRAS',
  'ALK', 'ROS1', 'BRAF', 'PD-L1/PD-1', 'MSI-H/dMMR', 'PIK3CA',
]

const PRIOR_TX_OPTIONS = [
  'Chemotherapy', 'Immunotherapy', 'Radiation', 'Surgery', 'Hormone therapy', 'PARP inhibitor',
]

function CheckIcon({ status }) {
  if (status === 'pass') return <CheckCircle2 className="w-3.5 h-3.5 text-[#1f6f4a] shrink-0 mt-0.5" />
  if (status === 'warn' || status === 'fail') return <AlertTriangle className="w-3.5 h-3.5 text-[#8c5a13] shrink-0 mt-0.5" />
  return <HelpCircle className="w-3.5 h-3.5 text-[#0d5c63] shrink-0 mt-0.5" />
}

function MatchScoreBadge({ score, tier }) {
  const cls =
    score >= 76 && tier !== 'needs_review'
      ? 'bg-[#eaf4ef] text-[#1f6f4a] border-[#b9dccb]'
      : score >= 50 && tier !== 'needs_review'
      ? 'bg-[#e6f1f1] text-[#0d5c63] border-[#b6d6d8]'
      : 'bg-[#fbf3e3] text-[#8c5a13] border-[#e8cfa0]'
  const label = tier === 'needs_review' || score < 50 ? 'review' : 'fit'
  return (
    <div className={`shrink-0 rounded-md border px-2.5 py-1.5 text-center min-w-[54px] ${cls}`}>
      <div className="mono text-[15px] font-semibold leading-none">{score}</div>
      <div className="text-[9.5px] uppercase tracking-wide mt-0.5 opacity-80">{label}</div>
    </div>
  )
}

export default function MatcherTab({ onOpenTrial, savedIds, onToggleSave }) {
  const [cancerType, setCancerType] = useState('Breast')
  const [stage, setStage] = useState('Not sure')
  const [biomarkers, setBiomarkers] = useState([])
  const [age, setAge] = useState('')
  const [sex, setSex] = useState('ALL')
  const [ecog, setEcog] = useState('')
  const [priorTx, setPriorTx] = useState([])
  const [zipCode, setZipCode] = useState('19713')
  const [maxMiles, setMaxMiles] = useState(60)
  const [deOnly, setDeOnly] = useState(false)
  const [includeActive, setIncludeActive] = useState(false)
  const [includeNeedsReview, setIncludeNeedsReview] = useState(false)

  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')

  const loadDemoExample = () => {
    setCancerType('Breast')
    setStage('Stage II')
    setBiomarkers(['TNBC'])
    setAge('54')
    setSex('FEMALE')
    setEcog('1')
    setPriorTx([])
    setZipCode('19713')
    setMaxMiles(60)
    setDeOnly(false)
    setIncludeActive(false)
    setIncludeNeedsReview(false)
    setResult(null)
  }

  const toggleItem = (list, setter, val) => {
    setter(list.includes(val) ? list.filter((x) => x !== val) : [...list, val])
  }

  const runMatch = async (e, overrides = {}) => {
    e?.preventDefault()
    const nextDeOnly = overrides.de_only ?? deOnly
    const nextIncludeActive = overrides.include_active_not_recruiting ?? includeActive
    const nextIncludeReview = overrides.include_needs_review ?? includeNeedsReview
    setLoading(true)
    setError('')
    try {
      const res = await api.matchTrials({
        cancer_type: cancerType,
        stage,
        biomarkers,
        age: age ? Number(age) : null,
        sex,
        ecog: ecog !== '' ? Number(ecog) : null,
        prior_treatments: priorTx,
        zip_code: zipCode.trim() || '19713',
        max_miles: Number(maxMiles),
        de_only: nextDeOnly,
        include_active_not_recruiting: nextIncludeActive,
        include_needs_review: nextIncludeReview,
        limit: 20,
      })
      setResult(res)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="h-full overflow-y-auto px-4 sm:px-7 py-5">
      <div className="max-w-7xl mx-auto grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Compact Intake Form (fits comfortably above the fold at 1280x712) */}
        <form onSubmit={runMatch} className="lg:col-span-4 surface-card rounded-lg p-5 space-y-3.5 h-fit no-print">
          <div>
            <div className="flex items-start justify-between gap-2">
              <h1 className="font-editorial text-[22px] font-semibold text-[#182026] leading-tight">
                Eligibility check
              </h1>
              <button
                type="button"
                onClick={loadDemoExample}
                className="text-[11px] font-medium text-[#0d5c63] hover:underline whitespace-nowrap pt-1.5 cursor-pointer"
              >
                Load example
              </button>
            </div>
            <p className="text-[12.5px] text-[#5a6672] mt-1 leading-snug">
              Compare your details against recruiting study protocols. Nothing you enter here is saved on our server.
            </p>
          </div>

          <div className="grid grid-cols-2 gap-2.5">
            <div>
              <label className="block text-[11.5px] font-medium text-[#43505c] mb-1">Cancer type</label>
              <select
                value={cancerType}
                onChange={(e) => setCancerType(e.target.value)}
                className="w-full text-[12.5px] px-2.5 py-1.5 rounded border bg-[#f8f7f4] text-[#182026] outline-none focus:border-[#0d5c63]"
                style={{ borderColor: 'var(--border-strong)' }}
              >
                {CANCER_OPTIONS.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-[11.5px] font-medium text-[#43505c] mb-1">Stage</label>
              <select
                value={stage}
                onChange={(e) => setStage(e.target.value)}
                className="w-full text-[12.5px] px-2.5 py-1.5 rounded border bg-[#f8f7f4] text-[#182026] outline-none focus:border-[#0d5c63]"
                style={{ borderColor: 'var(--border-strong)' }}
              >
                {['Stage I', 'Stage II', 'Stage III', 'Stage IV / Metastatic', 'Recurrent', 'Not sure'].map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="block text-[11.5px] font-medium text-[#43505c] mb-1">Age</label>
              <input
                type="number" min="0" max="120" value={age}
                onChange={(e) => setAge(e.target.value)}
                className="w-full mono text-[12.5px] px-2.5 py-1.5 rounded border bg-[#f8f7f4] text-[#182026] outline-none focus:border-[#0d5c63]"
                style={{ borderColor: 'var(--border-strong)' }}
              />
            </div>
            <div>
              <label className="block text-[11.5px] font-medium text-[#43505c] mb-1">Sex</label>
              <select
                value={sex} onChange={(e) => setSex(e.target.value)}
                className="w-full text-[12.5px] px-2 py-1.5 rounded border bg-[#f8f7f4] text-[#182026] outline-none"
                style={{ borderColor: 'var(--border-strong)' }}
              >
                <option value="FEMALE">Female</option>
                <option value="MALE">Male</option>
                <option value="ALL">Any</option>
              </select>
            </div>
            <div>
              <label className="block text-[11.5px] font-medium text-[#43505c] mb-1">ECOG</label>
              <select
                value={ecog} onChange={(e) => setEcog(e.target.value)}
                className="w-full mono text-[12.5px] px-2 py-1.5 rounded border bg-[#f8f7f4] text-[#182026] outline-none"
                style={{ borderColor: 'var(--border-strong)' }}
              >
                <option value="">Any</option>
                <option value="0">0</option>
                <option value="1">1</option>
                <option value="2">2</option>
                <option value="3">3</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-[11.5px] font-medium text-[#43505c] mb-1.5">Known biomarkers</label>
            <div className="flex flex-wrap gap-1.5">
              {BIOMARKER_OPTIONS.map((bm) => {
                const active = biomarkers.includes(bm)
                return (
                  <button
                    key={bm} type="button" onClick={() => toggleItem(biomarkers, setBiomarkers, bm)}
                    className={`mono text-[11px] px-2 py-0.5 rounded border transition cursor-pointer ${
                      active
                        ? 'bg-[#eef0f7] border-[#394878] text-[#394878] font-medium'
                        : 'bg-white border-[#dad6cc] text-[#5a6672] hover:border-[#b8b2a5]'
                    }`}
                  >
                    {bm}
                  </button>
                )
              })}
            </div>
          </div>

          <div>
            <label className="block text-[11.5px] font-medium text-[#43505c] mb-1.5">Prior treatments</label>
            <div className="flex flex-wrap gap-1.5">
              {PRIOR_TX_OPTIONS.map((tx) => {
                const active = priorTx.includes(tx)
                return (
                  <button
                    key={tx} type="button" onClick={() => toggleItem(priorTx, setPriorTx, tx)}
                    className={`text-[11px] px-2 py-0.5 rounded border transition cursor-pointer ${
                      active
                        ? 'bg-[#fbf3e3] border-[#8c5a13] text-[#8c5a13] font-medium'
                        : 'bg-white border-[#dad6cc] text-[#5a6672] hover:border-[#b8b2a5]'
                    }`}
                  >
                    {tx}
                  </button>
                )
              })}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 pt-0.5">
            <div>
              <label className="block text-[11.5px] font-medium text-[#43505c] mb-1">ZIP code</label>
              <input
                value={zipCode} onChange={(e) => setZipCode(e.target.value.slice(0, 5))}
                placeholder="19713"
                className="w-full mono text-[12.5px] px-2.5 py-1.5 rounded border bg-[#f8f7f4] text-[#182026] outline-none focus:border-[#0d5c63]"
                style={{ borderColor: 'var(--border-strong)' }}
              />
            </div>
            <div>
              <label className="block text-[11.5px] font-medium text-[#43505c] mb-1">
                Distance: <span className="mono text-[#0d5c63]">{maxMiles} mi</span>
              </label>
              <input
                type="range" min="15" max="150" step="5" value={maxMiles}
                onChange={(e) => setMaxMiles(e.target.value)}
                className="w-full accent-[#0d5c63] mt-1.5"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-[#43505c]">
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={deOnly}
                onChange={(e) => {
                  const next = e.target.checked
                  setDeOnly(next)
                  if (result) runMatch(null, { de_only: next })
                }}
                className="accent-[#1f6f4a]"
              />
              Delaware only
            </label>
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={includeActive}
                onChange={(e) => {
                  const next = e.target.checked
                  setIncludeActive(next)
                  if (result) runMatch(null, { include_active_not_recruiting: next })
                }}
                className="accent-[#0d5c63]"
              />
              Include closed active
            </label>
          </div>

          <button
            type="submit" disabled={loading}
            className="w-full py-2.5 rounded-md bg-[#0d5c63] hover:bg-[#09454b] text-white font-medium text-[13.5px] transition cursor-pointer disabled:opacity-60"
          >
            {loading ? 'Checking protocols...' : 'Check matching trials'}
          </button>
        </form>

        {/* Results */}
        <div className="lg:col-span-8 space-y-4">
          <div className="print-only mb-4 pb-3 border-b border-slate-300">
            <h1 className="font-editorial text-2xl font-bold">TrialScope Delaware — Appointment Discussion Sheet</h1>
            <p className="text-sm text-slate-600 mt-1">
              {cancerType} · {stage} · Age {age || 'N/A'} · Sex {sex} · Markers: {biomarkers.join(', ') || 'None'} · ZIP {zipCode} ({maxMiles} mi)
            </p>
          </div>

          {error && (
            <div className="rounded-md p-3 border border-[#e5bdbd] bg-[#fbeef0] text-sm text-[#9c2f2f]">{error}</div>
          )}

          {!result && !loading && (
            <div className="rounded-lg border border-dashed p-10 text-center space-y-2" style={{ borderColor: 'var(--border-strong)', background: 'var(--bg-subtle)' }}>
              <h2 className="font-editorial text-xl font-semibold text-[#182026]">
                A practical checklist for your next visit
              </h2>
              <p className="text-[13.5px] text-[#5a6672] max-w-md mx-auto leading-relaxed">
                Fill in the details on the left to review recruiting trials side by side, see which protocol rules line up, and print a clean summary sheet for your oncologist.
              </p>
            </div>
          )}

          {result && (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="font-editorial text-2xl font-semibold text-[#182026]">
                    {result.matches.length} matching trial{result.matches.length === 1 ? '' : 's'}
                  </h2>
                  <p className="text-[12px] text-[#66727f]">
                    Reviewed {result.total_candidates_screened}{' '}
                    {result.profile_summary?.de_only ? 'Delaware' : 'corridor'} studies matching{' '}
                    {(result.profile_summary?.cancer_type || cancerType).toLowerCase()} cancer
                    {result.hidden_review_count > 0 && (
                      <>
                        {' · '}
                        <span>{result.hidden_review_count} mismatched/non-treatment hidden</span>
                      </>
                    )}
                    {result.dropped_closed_count > 0 && (
                      <>
                        {' · '}
                        <span>{result.dropped_closed_count} newly closed dropped</span>
                      </>
                    )}
                  </p>
                  {result.live_status_note && (
                    <p className={`text-[11.5px] mono mt-0.5 ${result.checked_live ? 'text-[#1f6f4a]' : 'text-[#8c5a13]'}`}>
                      {result.checked_live && result.checked_live_at
                        ? `Checked live at ${formatShortUtc(result.checked_live_at)} on ClinicalTrials.gov`
                        : result.live_status_note}
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2 no-print">
                  {(result.hidden_review_count > 0 || includeNeedsReview) && (
                    <button
                      type="button"
                      onClick={() => {
                        const next = !includeNeedsReview
                        setIncludeNeedsReview(next)
                        runMatch(null, { include_needs_review: next })
                      }}
                      className="text-[12px] font-medium px-2.5 py-1.5 rounded-md border bg-white hover:bg-[#f1efe9] text-[#5a6672] cursor-pointer"
                      style={{ borderColor: 'var(--border-strong)' }}
                    >
                      {includeNeedsReview ? 'Hide review items' : `Show ${result.hidden_review_count} review`}
                    </button>
                  )}
                  <button
                    onClick={() => window.print()}
                    className="inline-flex items-center gap-1.5 text-[12px] font-medium px-3 py-1.5 rounded-md border bg-white hover:bg-[#f1efe9] text-[#182026] cursor-pointer"
                    style={{ borderColor: 'var(--border-strong)' }}
                  >
                    <Printer className="w-3.5 h-3.5 text-[#0d5c63]" /> Print visit sheet
                  </button>
                </div>
              </div>

              {result.matches.length === 0 && (
                <div className="rounded-lg border border-dashed p-8 text-center text-[13px] text-[#5a6672]" style={{ borderColor: 'var(--border-strong)', background: 'var(--bg-subtle)' }}>
                  No strong or possible matches met these criteria within {maxMiles} miles.
                  Try expanding distance, unchecking Delaware only, or reviewing hidden items.
                </div>
              )}

              <div className="space-y-3">
                {result.matches.map((m) => {
                  const st = statusMeta(m.trial.status)
                  const saved = savedIds.has(m.trial.nct_id)
                  return (
                    <article key={m.trial.nct_id} className="surface-card rounded-lg p-4 sm:p-5 space-y-3 print-card animate-fade-up">
                      <div className="flex items-start gap-3.5">
                        <MatchScoreBadge score={m.match_score} tier={m.overall_fit} />
                        <div className="flex-1 min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5 mb-1">
                            <button
                              onClick={() => onOpenTrial(m.trial.nct_id)}
                              className="mono text-[11.5px] font-medium text-[#0d5c63] hover:underline cursor-pointer"
                            >
                              {m.trial.nct_id}
                            </button>
                            <span className={`text-[10.5px] px-1.5 py-0.5 rounded border ${st.cls}`}>{st.label}</span>
                            <span className="text-[10.5px] px-1.5 py-0.5 rounded bg-[#f1efe9] text-[#43505c] border border-[#e3e0d8]">
                              {m.trial.phase}
                            </span>
                            {m.trial.has_de_site && (() => {
                              const nearestIsDe = /\bDelaware\b/i.test(m.trial.nearest_site || '')
                              return nearestIsDe ? (
                                <span className="text-[10.5px] px-1.5 py-0.5 rounded bg-[#eaf4ef] text-[#1f6f4a] border border-[#b9dccb]">
                                  Delaware site
                                </span>
                              ) : (
                                <span
                                  title="Nearest open site is out of state; this study also lists a Delaware location (check Locations tab for site status)."
                                  className="text-[10.5px] px-1.5 py-0.5 rounded bg-[#f4f7f5] text-[#466357] border border-[#cddbd3]"
                                >
                                  Also in DE
                                </span>
                              )
                            })()}
                            {m.trial.distance_miles !== null && (
                              <span className="mono text-[11.5px] text-[#0d5c63] inline-flex items-center gap-0.5 ml-auto">
                                <MapPin className="w-3 h-3" /> {m.trial.distance_miles} mi
                              </span>
                            )}
                          </div>
                          <button
                            onClick={() => onOpenTrial(m.trial.nct_id)}
                            className="text-left text-[15px] font-semibold text-[#182026] hover:text-[#0d5c63] leading-snug cursor-pointer"
                          >
                            {m.trial.title}
                          </button>
                          {m.trial.nearest_site && (
                            <div className="text-[12px] text-[#66727f] mt-0.5">{m.trial.nearest_site}</div>
                          )}
                          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[11px] mono text-[#66727f] mt-1">
                            <span className={m.trial.checked_live ? 'text-[#1f6f4a]' : 'text-[#8c5a13]'}>
                              {m.trial.checked_live && m.trial.checked_live_at
                                ? `Checked live at ${formatShortUtc(m.trial.checked_live_at)}`
                                : `Not checked live, data from ${result.snapshot_date || m.trial.last_updated || 'snapshot'}`}
                            </span>
                            {m.trial.last_updated && <span>· Updated {m.trial.last_updated}</span>}
                            <a
                              href={m.trial.url}
                              target="_blank"
                              rel="noreferrer"
                              className="text-[#0d5c63] hover:underline inline-flex items-center gap-0.5"
                            >
                              ClinicalTrials.gov <ExternalLink className="w-3 h-3" />
                            </a>
                          </div>
                        </div>
                        <button
                          onClick={() => onToggleSave(m.trial)}
                          className="no-print text-[#66727f] hover:text-[#0d5c63] cursor-pointer shrink-0"
                        >
                          {saved ? <BookmarkCheck className="w-4 h-4 text-[#0d5c63]" /> : <Bookmark className="w-4 h-4" />}
                        </button>
                      </div>

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2 pt-3 border-t" style={{ borderColor: 'var(--border)' }}>
                        {m.checks.map((c, idx) => (
                          <div key={idx} className="flex items-start gap-2 text-[12px]">
                            <CheckIcon status={c.status} />
                            <div className="min-w-0">
                              <span className="font-semibold text-[#182026]">{c.criterion}:</span>{' '}
                              <span className="text-[#43505c]">{c.detail}</span>
                              {c.evidence && (
                                <div className="text-[11px] text-[#66727f] italic mt-0.5 line-clamp-1">
                                  “{c.evidence}”
                                </div>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>

                      {m.questions_for_doctor?.length > 0 && (
                        <div className="rounded-md p-3 border text-[12px]" style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}>
                          <div className="font-semibold text-[#182026] mb-1">Questions for your oncologist</div>
                          <ul className="list-disc list-inside text-[#43505c] space-y-0.5">
                            {m.questions_for_doctor.map((q, qi) => <li key={qi}>{q}</li>)}
                          </ul>
                        </div>
                      )}
                    </article>
                  )
                })}
              </div>

              <p className="text-[11.5px] text-[#66727f] pt-1">{result.disclaimer}</p>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
