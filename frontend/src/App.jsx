import { useEffect, useMemo, useState } from 'react'
import { Bookmark, X, ExternalLink, Trash2 } from 'lucide-react'
import { api, statusMeta } from './api'
import NavigatorTab from './components/NavigatorTab'
import MatcherTab from './components/MatcherTab'
import ExplorerTab from './components/ExplorerTab'
import EvalsTab from './components/EvalsTab'
import TrialDrawer from './components/TrialDrawer'

const TABS = [
  { id: 'navigator', label: 'Ask & Search' },
  { id: 'matcher', label: 'Eligibility Check' },
  { id: 'explorer', label: 'Delaware & FDA Data' },
  { id: 'evals', label: 'How It Works' },
]

const VALID_TABS = new Set(TABS.map((t) => t.id))

function readInitialParams() {
  try {
    const params = new URLSearchParams(window.location.search)
    const rawTab = params.get('tab') || ''
    const rawTrial = (params.get('trial') || '').toUpperCase().trim()
    return {
      tab: VALID_TABS.has(rawTab) ? rawTab : 'navigator',
      trial: /^NCT\d{8}$/.test(rawTrial) ? rawTrial : null,
    }
  } catch {
    return { tab: 'navigator', trial: null }
  }
}

export default function App() {
  const initial = useMemo(() => readInitialParams(), [])
  const [activeTab, setActiveTab] = useState(initial.tab)
  const [stats, setStats] = useState(null)
  const [evals, setEvals] = useState(null)
  const [apiOnline, setApiOnline] = useState(null)
  const [drawerNctId, setDrawerNctId] = useState(initial.trial)
  const [showSaved, setShowSaved] = useState(false)
  const [showAbout, setShowAbout] = useState(false)
  const [savedTrials, setSavedTrials] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem('trialscope_saved') || '[]')
    } catch {
      return []
    }
  })

  useEffect(() => {
    try {
      const url = new URL(window.location.href)
      if (activeTab === 'navigator') url.searchParams.delete('tab')
      else url.searchParams.set('tab', activeTab)
      if (drawerNctId) url.searchParams.set('trial', drawerNctId)
      else url.searchParams.delete('trial')
      window.history.replaceState({}, '', url.pathname + url.search + url.hash)
    } catch {
      // ignore URL sync errors
    }
  }, [activeTab, drawerNctId])

  useEffect(() => {
    api
      .stats()
      .then((s) => {
        setStats(s)
        setApiOnline(true)
      })
      .catch(() => setApiOnline(false))
    api
      .evals()
      .then(setEvals)
      .catch(() => {})
  }, [])

  useEffect(() => {
    try {
      localStorage.setItem('trialscope_saved', JSON.stringify(savedTrials))
    } catch {
      // ignore storage errors
    }
  }, [savedTrials])

  const savedIds = useMemo(() => new Set(savedTrials.map((t) => t.nct_id)), [savedTrials])

  const handleToggleSave = (trial) => {
    setSavedTrials((prev) => {
      if (prev.some((t) => t.nct_id === trial.nct_id)) {
        return prev.filter((t) => t.nct_id !== trial.nct_id)
      }
      return [
        {
          nct_id: trial.nct_id,
          title: trial.title,
          status: trial.status,
          phase: trial.phase,
          has_de_site: trial.has_de_site,
          url: trial.url || `https://clinicaltrials.gov/study/${trial.nct_id}`,
        },
        ...prev,
      ]
    })
  }

  return (
    <div className="h-screen flex flex-col overflow-hidden" style={{ background: 'var(--bg-page)', color: 'var(--ink)' }}>
      {/* Editorial Top Header */}
      <header
        className="no-print shrink-0 border-b px-4 sm:px-7 h-15 flex items-center justify-between gap-4"
        style={{ background: 'var(--bg-surface)', borderColor: 'var(--border)' }}
      >
        <div className="flex items-center gap-6 min-w-0">
          <button
            onClick={() => setActiveTab('navigator')}
            className="flex items-center gap-2.5 shrink-0 cursor-pointer text-left"
          >
            <svg width="26" height="26" viewBox="0 0 32 32" fill="none" aria-hidden="true">
              <rect width="32" height="32" rx="7" fill="#0d5c63" />
              <path d="M16 7.5v17M7.5 16h17" stroke="#f8f7f4" strokeWidth="2.5" strokeLinecap="round" />
            </svg>
            <span className="flex items-baseline gap-1.5">
              <span className="font-editorial text-[19px] font-semibold tracking-tight text-[#182026]">
                TrialScope
              </span>
              <span className="text-[11px] font-medium tracking-wide uppercase text-[#0d5c63]">
                Delaware
              </span>
            </span>
          </button>

          {/* Calm underline navigation tabs */}
          <nav className="flex items-center gap-1 sm:gap-2 overflow-x-auto h-15" aria-label="Primary navigation">
            {TABS.map((t) => {
              const active = activeTab === t.id
              return (
                <button
                  key={t.id}
                  onClick={() => setActiveTab(t.id)}
                  className={`h-full px-2.5 sm:px-3 text-[13px] whitespace-nowrap border-b-2 transition cursor-pointer ${
                    active
                      ? 'border-[#0d5c63] text-[#182026] font-semibold'
                      : 'border-transparent text-[#5a6672] hover:text-[#182026] font-medium'
                  }`}
                >
                  {t.label}
                </button>
              )
            })}
          </nav>
        </div>

        <div className="flex items-center gap-3 shrink-0">
          <div className="hidden lg:flex items-center gap-2 text-[12px] text-[#5a6672]">
            <span
              className="w-2 h-2 rounded-full"
              style={{
                background: apiOnline === true ? '#1f6f4a' : apiOnline === false ? '#9c2f2f' : '#b8860b',
              }}
            />
            <span>
              {stats?.totals?.trials
                ? `${stats.totals.trials.toLocaleString()} trials indexed`
                : apiOnline === false
                ? 'Server offline'
                : 'Loading index...'}
            </span>
          </div>

          <button
            onClick={() => setShowSaved(true)}
            className="inline-flex items-center gap-1.5 text-[12px] font-medium px-3 py-1.5 rounded-md border transition cursor-pointer hover:bg-[#f1efe9]"
            style={{ borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
          >
            <Bookmark className="w-3.5 h-3.5 text-[#0d5c63]" />
            <span>Saved</span>
            <span className="mono text-[11px] text-[#5a6672]">{savedTrials.length}</span>
          </button>
        </div>
      </header>

      {/* Stale data warning (> 3 days since newest trial update) */}
      {stats?.is_stale && (
        <div
          className="no-print shrink-0 border-b px-4 sm:px-7 py-1.5 text-center text-[12px]"
          style={{ background: 'var(--ochre-soft)', borderColor: 'var(--ochre-border)', color: '#7a4f10' }}
        >
          <strong className="font-semibold">Data freshness warning:</strong>{' '}
          The newest trial update in this snapshot is{' '}
          <span className="mono font-medium">{stats.newest_trial_update || 'unknown'}</span>{' '}
          ({stats.data_age_days} days old). Live checks run per query when ClinicalTrials.gov is reachable.
        </div>
      )}

      {/* Main Content */}
      <main className="flex-1 min-h-0 overflow-hidden">
        <div className={activeTab === 'navigator' ? 'h-full' : 'hidden'}>
          <NavigatorTab
            stats={stats}
            evals={evals}
            onOpenTrial={setDrawerNctId}
            onNavigateTab={setActiveTab}
            savedIds={savedIds}
            onToggleSave={handleToggleSave}
          />
        </div>
        {activeTab === 'matcher' && (
          <MatcherTab
            onOpenTrial={setDrawerNctId}
            savedIds={savedIds}
            onToggleSave={handleToggleSave}
          />
        )}
        {activeTab === 'explorer' && <ExplorerTab stats={stats} />}
        {activeTab === 'evals' && <EvalsTab stats={stats} />}
      </main>

      {/* Quiet Footer Disclaimer */}
      <footer
        className="no-print shrink-0 border-t px-4 py-2 text-center text-[11px] text-[#66727f]"
        style={{ borderColor: 'var(--border)', background: 'var(--bg-surface)' }}
      >
        <span>
          For informational research only — not medical advice. Always discuss trial options with your oncologist. Data from ClinicalTrials.gov, PubMed, openFDA, and NCI/CDC.
        </span>
        {' · '}
        <button
          type="button"
          onClick={() => setShowAbout(true)}
          className="text-[#0d5c63] hover:underline font-medium cursor-pointer"
        >
          About &amp; Privacy
        </button>
      </footer>

      {/* Trial Detail Slide-over Drawer */}
      <TrialDrawer
        nctId={drawerNctId}
        zipCode="19713"
        onClose={() => setDrawerNctId(null)}
        isSaved={drawerNctId ? savedIds.has(drawerNctId) : false}
        onToggleSave={handleToggleSave}
      />

      {/* About & Privacy Modal */}
      {showAbout && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 no-print">
          <div className="absolute inset-0 bg-[#182026]/35 backdrop-blur-[1px]" onClick={() => setShowAbout(false)} />
          <div
            className="relative z-10 w-full max-w-lg rounded-lg border p-5 space-y-4 max-h-[85vh] overflow-y-auto"
            style={{ background: 'var(--bg-surface)', borderColor: 'var(--border-strong)', boxShadow: 'var(--shadow-sm)' }}
          >
            <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: 'var(--border)' }}>
              <h3 className="font-editorial text-xl font-semibold text-[#182026]">
                About &amp; Privacy
              </h3>
              <button onClick={() => setShowAbout(false)} className="text-[#66727f] hover:text-[#182026] cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-3 text-[13px] text-[#43505c] leading-relaxed">
              <div>
                <h4 className="font-semibold text-[#182026] mb-1">Privacy</h4>
                <p>
                  TrialScope Delaware does <strong className="font-medium text-[#182026]">not</strong> store, save, or log any health details, eligibility inputs, ZIP codes, or questions on the server. Queries are processed in memory only to return cited public records. Your saved trial shortlist stays exclusively in your own browser&apos;s local storage.
                </p>
              </div>

              <div>
                <h4 className="font-semibold text-[#182026] mb-1">Public data sources</h4>
                <ul className="list-disc list-inside space-y-0.5 text-[12.5px]">
                  <li>ClinicalTrials.gov API v2 (oncology studies in DE, PA, MD, NJ)</li>
                  <li>PubMed / NCBI E-Utilities (peer-reviewed research summaries)</li>
                  <li>openFDA Drug Labels &amp; FAERS (reports do not prove causation)</li>
                  <li>NCI &amp; CDC State Cancer Profiles (Delaware county rates)</li>
                </ul>
              </div>

              <div>
                <h4 className="font-semibold text-[#182026] mb-1">Verification &amp; limitations</h4>
                <p className="text-[12.5px]">
                  Every inline citation ID (NCT, PMID, FDA, DE-SCP) is checked against the retrieved records before display, and right-rail trial cards are synced directly to the trials cited in the answer. Eligibility scores are screening aids only — always confirm final criteria, costs, and enrollment status with the study team and your oncologist.
                </p>
              </div>

              <div className="pt-2 border-t text-[12px] text-[#66727f]" style={{ borderColor: 'var(--border)' }}>
                Built by <span className="font-medium text-[#182026]">Chandra Darapaneni</span> (M.S., University of Delaware).{' '}
                <a
                  href="https://github.com/chandu1512/TrialScope-Delaware"
                  target="_blank"
                  rel="noreferrer"
                  className="text-[#0d5c63] hover:underline inline-flex items-center gap-0.5"
                >
                  Source code <ExternalLink className="w-3 h-3" />
                </a>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Saved Shortlist Modal */}
      {showSaved && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 no-print">
          <div className="absolute inset-0 bg-[#182026]/35 backdrop-blur-[1px]" onClick={() => setShowSaved(false)} />
          <div
            className="relative z-10 w-full max-w-lg rounded-lg border p-5 space-y-4 max-h-[80vh] flex flex-col"
            style={{ background: 'var(--bg-surface)', borderColor: 'var(--border-strong)', boxShadow: 'var(--shadow-sm)' }}
          >
            <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: 'var(--border)' }}>
              <h3 className="font-editorial text-lg font-semibold text-[#182026]">
                Saved trials ({savedTrials.length})
              </h3>
              <button onClick={() => setShowSaved(false)} className="text-[#66727f] hover:text-[#182026] cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="overflow-y-auto space-y-2.5 flex-1">
              {savedTrials.length === 0 ? (
                <p className="text-[13px] text-[#66727f] py-8 text-center leading-relaxed">
                  Bookmark trials as you browse to keep a short list ready for your next oncology appointment.
                </p>
              ) : (
                savedTrials.map((t) => {
                  const st = statusMeta(t.status)
                  return (
                    <div
                      key={t.nct_id}
                      className="rounded-md p-3 border text-xs flex items-start justify-between gap-3"
                      style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 mb-1">
                          <button
                            onClick={() => {
                              setShowSaved(false)
                              setDrawerNctId(t.nct_id)
                            }}
                            className="mono font-medium text-[#0d5c63] hover:underline cursor-pointer"
                          >
                            {t.nct_id}
                          </button>
                          <span className={`text-[10px] px-1.5 py-0.5 rounded border ${st.cls}`}>{st.label}</span>
                        </div>
                        <div className="text-[#182026] leading-snug line-clamp-2">{t.title}</div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <a href={t.url} target="_blank" rel="noreferrer" className="text-[#66727f] hover:text-[#0d5c63]">
                          <ExternalLink className="w-3.5 h-3.5" />
                        </a>
                        <button onClick={() => handleToggleSave(t)} className="text-[#66727f] hover:text-[#9c2f2f] cursor-pointer">
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  )
                })
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
