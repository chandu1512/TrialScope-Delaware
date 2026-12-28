import { useEffect, useMemo, useState } from 'react'
import {
  MessageSquareText,
  Stethoscope,
  BarChart3,
  Cpu,
  Bookmark,
  X,
  ExternalLink,
  Trash2,
} from 'lucide-react'
import { api, statusMeta } from './api'
import NavigatorTab from './components/NavigatorTab'
import MatcherTab from './components/MatcherTab'
import ExplorerTab from './components/ExplorerTab'
import EvalsTab from './components/EvalsTab'
import TrialDrawer from './components/TrialDrawer'

const TABS = [
  { id: 'navigator', label: 'AI Navigator', icon: MessageSquareText },
  { id: 'matcher', label: 'Trial Matcher', icon: Stethoscope },
  { id: 'explorer', label: 'DE & FDA Explorer', icon: BarChart3 },
  { id: 'evals', label: 'Architecture & Evals', icon: Cpu },
]

export default function App() {
  const [activeTab, setActiveTab] = useState('navigator')
  const [stats, setStats] = useState(null)
  const [apiOnline, setApiOnline] = useState(null)
  const [drawerNctId, setDrawerNctId] = useState(null)
  const [showSaved, setShowSaved] = useState(false)
  const [savedTrials, setSavedTrials] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem('trialscope_saved') || '[]')
    } catch {
      return []
    }
  })

  useEffect(() => {
    api
      .stats()
      .then((s) => {
        setStats(s)
        setApiOnline(true)
      })
      .catch(() => setApiOnline(false))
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
    <div className="h-screen flex flex-col overflow-hidden">
      {/* Top Navigation Shell */}
      <header
        className="no-print shrink-0 border-b px-4 sm:px-6 h-16 flex items-center justify-between gap-4"
        style={{ background: 'rgba(10, 17, 30, 0.92)', backdropFilter: 'blur(10px)', borderColor: 'var(--border)' }}
      >
        <div className="flex items-center gap-3 shrink-0">
          <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-cyan-400 to-teal-600 flex items-center justify-center font-bold text-slate-950 text-sm shadow-lg shadow-cyan-500/15">
            TS
          </div>
          <div className="leading-tight">
            <div className="font-bold text-sm sm:text-base text-white tracking-tight">
              TrialScope <span className="text-cyan-400">Delaware</span>
            </div>
            <div className="text-[11px] text-slate-400 hidden sm:block">
              Oncology Clinical Trial & Evidence Navigator
            </div>
          </div>
        </div>

        {/* Center Tabs */}
        <nav className="flex items-center gap-1 overflow-x-auto">
          {TABS.map((t) => {
            const Icon = t.icon
            const active = activeTab === t.id
            return (
              <button
                key={t.id}
                onClick={() => setActiveTab(t.id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium inline-flex items-center gap-1.5 whitespace-nowrap transition cursor-pointer ${
                  active
                    ? 'bg-cyan-500/15 text-cyan-300 border border-cyan-500/35'
                    : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/50 border border-transparent'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span className="hidden md:inline">{t.label}</span>
              </button>
            )
          })}
        </nav>

        {/* Right Status + Shortlist */}
        <div className="flex items-center gap-2 shrink-0">
          <button
            onClick={() => setShowSaved(true)}
            className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg border border-slate-700/80 hover:border-cyan-500/40 text-slate-300 hover:text-white transition cursor-pointer"
          >
            <Bookmark className="w-3.5 h-3.5 text-cyan-400" />
            <span className="mono">{savedTrials.length}</span>
          </button>
          <div className="hidden lg:flex items-center gap-1.5 text-[11px] mono text-slate-400 px-2.5 py-1 rounded-lg bg-slate-900/70 border border-slate-800">
            <span
              className={`w-2 h-2 rounded-full ${
                apiOnline === true ? 'bg-emerald-400' : apiOnline === false ? 'bg-rose-400' : 'bg-amber-400'
              }`}
            />
            {stats?.totals?.chunks ? `${stats.totals.chunks.toLocaleString()} chunks` : apiOnline === false ? 'Offline' : 'Connecting...'}
          </div>
        </div>
      </header>

      {/* Main Content Area */}
      <main className="flex-1 min-h-0 overflow-hidden">
        {activeTab === 'navigator' && (
          <NavigatorTab
            stats={stats}
            onOpenTrial={setDrawerNctId}
            savedIds={savedIds}
            onToggleSave={handleToggleSave}
          />
        )}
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

      {/* Global Clinical Disclaimer Footer */}
      <footer
        className="no-print shrink-0 border-t px-4 py-1.5 text-center text-[10px] text-slate-500"
        style={{ borderColor: 'var(--border)', background: 'var(--bg-primary)' }}
      >
        Informational oncology research tool — NOT medical advice. Data: ClinicalTrials.gov v2 · PubMed · openFDA/FAERS · NCI/CDC State Cancer Profiles.
      </footer>

      {/* Trial Detail Slide-over Drawer */}
      <TrialDrawer
        nctId={drawerNctId}
        zipCode="19713"
        onClose={() => setDrawerNctId(null)}
        isSaved={drawerNctId ? savedIds.has(drawerNctId) : false}
        onToggleSave={handleToggleSave}
      />

      {/* Saved Shortlist Modal */}
      {showSaved && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 no-print">
          <div className="absolute inset-0 bg-black/65" onClick={() => setShowSaved(false)} />
          <div
            className="relative z-10 w-full max-w-lg rounded-2xl border p-5 space-y-4 max-h-[80vh] flex flex-col"
            style={{ background: 'var(--bg-secondary)', borderColor: 'var(--border-strong)' }}
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-white">Saved Trial Shortlist ({savedTrials.length})</h3>
              <button onClick={() => setShowSaved(false)} className="text-slate-400 hover:text-white cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="overflow-y-auto space-y-2.5 flex-1">
              {savedTrials.length === 0 ? (
                <p className="text-xs text-slate-400 py-8 text-center">
                  Bookmark any clinical trial from the AI Navigator, Trial Matcher, or Detail Drawer to keep a shortlist for your oncologist visit.
                </p>
              ) : (
                savedTrials.map((t) => {
                  const st = statusMeta(t.status)
                  return (
                    <div key={t.nct_id} className="rounded-xl p-3 border text-xs flex items-start justify-between gap-2" style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}>
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 mb-1">
                          <button
                            onClick={() => {
                              setShowSaved(false)
                              setDrawerNctId(t.nct_id)
                            }}
                            className="mono font-semibold text-cyan-300 hover:underline cursor-pointer"
                          >
                            {t.nct_id}
                          </button>
                          <span className={`text-[10px] px-1.5 py-0.5 rounded border ${st.cls}`}>{st.label}</span>
                        </div>
                        <div className="text-slate-200 line-clamp-2">{t.title}</div>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <a href={t.url} target="_blank" rel="noreferrer" className="text-slate-400 hover:text-cyan-300">
                          <ExternalLink className="w-3.5 h-3.5" />
                        </a>
                        <button onClick={() => handleToggleSave(t)} className="text-slate-400 hover:text-rose-300 cursor-pointer">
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
