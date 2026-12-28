import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  Send,
  Sparkles,
  Filter,
  ShieldCheck,
  MapPin,
  Clock,
  Bookmark,
  BookmarkCheck,
  ExternalLink,
  RotateCcw,
} from 'lucide-react'
import { api, statusMeta } from '../api'

const EXAMPLE_QUESTIONS = [
  { label: 'DE Breast Cancer', q: 'Are there breast cancer trials recruiting near Newark, Delaware?' },
  { label: 'TNBC Trials', q: 'Which recruiting trials target triple negative breast cancer (TNBC)?' },
  { label: 'FDA Drug Safety', q: 'Explain the side effects and FAERS warnings of pembrolizumab (Keytruda).' },
  { label: 'DE Disparities', q: 'What are the cancer mortality and incidence rates in Delaware by county?' },
  { label: 'Helen F. Graham', q: 'What clinical trials is Helen F. Graham Cancer Center running?' },
  { label: 'KRAS G12C Lung', q: 'Are there KRAS G12C lung cancer trials in the DE/PA/MD/NJ corridor?' },
]

function SourcePill({ source, onOpenTrial }) {
  const palette = {
    trial: 'bg-cyan-500/12 text-cyan-300 border-cyan-500/30 hover:bg-cyan-500/20',
    pubmed: 'bg-violet-500/12 text-violet-300 border-violet-500/30 hover:bg-violet-500/20',
    fda: 'bg-amber-500/12 text-amber-300 border-amber-500/30 hover:bg-amber-500/20',
    epidemiology: 'bg-emerald-500/12 text-emerald-300 border-emerald-500/30 hover:bg-emerald-500/20',
  }
  const cls = palette[source.type] || palette.trial
  const prefix =
    source.type === 'trial'
      ? source.id
      : source.type === 'pubmed'
      ? `PMID:${source.id}`
      : source.type === 'fda'
      ? `FDA:${source.id}`
      : source.id

  if (source.type === 'trial') {
    return (
      <button
        onClick={() => onOpenTrial(source.id)}
        title={source.title}
        className={`mono text-[11px] px-2 py-0.5 rounded border inline-flex items-center gap-1 transition cursor-pointer ${cls}`}
      >
        {source.verified_in_answer && <ShieldCheck className="w-3 h-3" />}
        {prefix}
      </button>
    )
  }
  return (
    <a
      href={source.url}
      target="_blank"
      rel="noreferrer"
      title={source.title}
      className={`mono text-[11px] px-2 py-0.5 rounded border inline-flex items-center gap-1 transition ${cls}`}
    >
      {source.verified_in_answer && <ShieldCheck className="w-3 h-3" />}
      {prefix}
    </a>
  )
}

function TrialCardMini({ card, onOpenTrial, isSaved, onToggleSave }) {
  const st = statusMeta(card.status)
  return (
    <div
      className="rounded-xl p-3.5 border transition hover:border-cyan-500/45 flex flex-col gap-2"
      style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            onClick={() => onOpenTrial(card.nct_id)}
            className="mono text-[11px] font-semibold text-cyan-300 hover:underline cursor-pointer"
          >
            {card.nct_id}
          </button>
          <span className={`text-[10px] px-1.5 py-0.5 rounded border ${st.cls}`}>{st.label}</span>
          {card.has_de_site && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/25">
              DE
            </span>
          )}
        </div>
        <button
          onClick={() => onToggleSave(card)}
          className="text-slate-400 hover:text-cyan-300 transition cursor-pointer shrink-0"
          title={isSaved ? 'Saved' : 'Save trial'}
        >
          {isSaved ? <BookmarkCheck className="w-4 h-4 text-cyan-300" /> : <Bookmark className="w-4 h-4" />}
        </button>
      </div>
      <button
        onClick={() => onOpenTrial(card.nct_id)}
        className="text-left text-xs font-medium text-slate-100 leading-snug line-clamp-2 hover:text-cyan-200 transition cursor-pointer"
      >
        {card.title}
      </button>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-400">
        <span>{card.phase}</span>
        {card.distance_miles !== null && card.distance_miles !== undefined && (
          <span className="mono text-cyan-300">{card.distance_miles} mi</span>
        )}
        {card.nearest_site && (
          <span className="inline-flex items-center gap-1 truncate max-w-full">
            <MapPin className="w-3 h-3 shrink-0" />
            <span className="truncate">{card.nearest_site}</span>
          </span>
        )}
      </div>
      {card.biomarkers?.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {card.biomarkers.slice(0, 3).map((b) => (
            <span key={b} className="mono text-[10px] px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-300 border border-violet-500/25">
              {b}
            </span>
          ))}
        </div>
      )}
      <div className="flex items-center justify-between pt-1 border-t border-slate-800/80 text-[11px]">
        <button
          onClick={() => onOpenTrial(card.nct_id)}
          className="text-cyan-300 hover:text-cyan-200 font-medium cursor-pointer"
        >
          View protocol →
        </button>
        <a
          href={card.url}
          target="_blank"
          rel="noreferrer"
          className="text-slate-400 hover:text-slate-200 inline-flex items-center gap-1"
        >
          CT.gov <ExternalLink className="w-3 h-3" />
        </a>
      </div>
    </div>
  )
}

export default function NavigatorTab({ stats, onOpenTrial, savedIds, onToggleSave }) {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [showFilters, setShowFilters] = useState(false)
  const [deOnly, setDeOnly] = useState(false)
  const [recruitingOnly, setRecruitingOnly] = useState(false)
  const [cancerFilter, setCancerFilter] = useState('')
  const [zipCode, setZipCode] = useState('19713')
  const [latestCards, setLatestCards] = useState([])
  const endRef = useRef(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  const sendMessage = async (presetText) => {
    const question = (presetText ?? input).trim()
    if (!question || loading) return
    setInput('')

    const history = messages.slice(-6).map((m) => ({ role: m.role, content: m.text }))
    const userMsg = { role: 'user', text: question }
    const assistantIdx = messages.length + 1

    setMessages((prev) => [
      ...prev,
      userMsg,
      { role: 'assistant', text: '', sources: [], grounding: null, streaming: true },
    ])
    setLoading(true)

    const filters = {
      de_only: deOnly,
      recruiting_only: recruitingOnly,
      cancer_types: cancerFilter ? [cancerFilter] : [],
      zip_code: zipCode.trim() || null,
    }

    try {
      await api.askStream(
        { question, history, filters, top_k: 8 },
        {
          onMeta: (meta) => {
            if (meta.trial_cards?.length) setLatestCards(meta.trial_cards)
            setMessages((prev) =>
              prev.map((m, i) =>
                i === assistantIdx
                  ? {
                      ...m,
                      sources: meta.sources || [],
                      retrievalMs: meta.retrieval_time_ms,
                      queryExpanded: meta.query_expanded,
                    }
                  : m
              )
            )
          },
          onToken: (tok) => {
            setMessages((prev) =>
              prev.map((m, i) => (i === assistantIdx ? { ...m, text: m.text + tok } : m))
            )
          },
          onDone: (done) => {
            setMessages((prev) =>
              prev.map((m, i) =>
                i === assistantIdx
                  ? {
                      ...m,
                      streaming: false,
                      grounding: done.grounding,
                      totalTime: done.total_time_s,
                    }
                  : m
              )
            )
          },
        }
      )
    } catch (err) {
      setMessages((prev) =>
        prev.map((m, i) =>
          i === assistantIdx
            ? {
                ...m,
                streaming: false,
                text: `Unable to reach the TrialScope API (${err.message}). Make sure the backend is running on port 8000.`,
              }
            : m
        )
      )
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="h-full grid grid-cols-1 xl:grid-cols-12 overflow-hidden">
      {/* Main Chat Column */}
      <div className="xl:col-span-8 flex flex-col min-h-0 h-full overflow-hidden">
        {/* Compact Filter Bar */}
        <div
          className="px-4 sm:px-6 py-2.5 border-b flex flex-wrap items-center justify-between gap-2"
          style={{ borderColor: 'var(--border)', background: 'rgba(12, 20, 36, 0.55)' }}
        >
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setShowFilters((v) => !v)}
              className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-lg border border-slate-700 hover:border-cyan-500/40 text-slate-300 cursor-pointer"
            >
              <Filter className="w-3.5 h-3.5 text-cyan-400" /> Filters
            </button>
            <button
              onClick={() => setDeOnly((v) => !v)}
              className={`text-xs px-2.5 py-1 rounded-lg border transition cursor-pointer ${
                deOnly
                  ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                  : 'border-slate-700/80 text-slate-400 hover:text-slate-200'
              }`}
            >
              DE Sites Only
            </button>
            <button
              onClick={() => setRecruitingOnly((v) => !v)}
              className={`text-xs px-2.5 py-1 rounded-lg border transition cursor-pointer ${
                recruitingOnly
                  ? 'bg-cyan-500/15 border-cyan-500/40 text-cyan-300'
                  : 'border-slate-700/80 text-slate-400 hover:text-slate-200'
              }`}
            >
              Recruiting Only
            </button>
            {(showFilters || cancerFilter) && (
              <>
                <select
                  value={cancerFilter}
                  onChange={(e) => setCancerFilter(e.target.value)}
                  className="text-xs px-2.5 py-1 rounded-lg border border-slate-700 bg-slate-900 text-slate-200 outline-none"
                >
                  <option value="">All Cancer Types</option>
                  {['Breast', 'Lung', 'Colorectal', 'Prostate', 'Melanoma', 'Pancreatic', 'Ovarian', 'Leukemia', 'Lymphoma', 'Bladder', 'Kidney', 'Brain', 'Pediatric'].map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                <input
                  value={zipCode}
                  onChange={(e) => setZipCode(e.target.value.slice(0, 5))}
                  placeholder="DE ZIP"
                  className="w-20 mono text-xs px-2 py-1 rounded-lg border border-slate-700 bg-slate-900 text-slate-200 outline-none"
                />
              </>
            )}
          </div>
          {messages.length > 0 && (
            <button
              onClick={() => {
                setMessages([])
                setLatestCards([])
              }}
              className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-slate-200 cursor-pointer"
            >
              <RotateCcw className="w-3.5 h-3.5" /> New Chat
            </button>
          )}
        </div>

        {/* Scrollable Message Stream */}
        <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-5">
          {messages.length === 0 ? (
            <div className="max-w-2xl mx-auto py-6 sm:py-10 animate-fade-up">
              <div className="inline-flex items-center gap-2 text-xs font-medium px-3 py-1 rounded-full bg-cyan-500/10 text-cyan-300 border border-cyan-500/25 mb-4">
                <Sparkles className="w-3.5 h-3.5" />
                Hybrid RRF Search · Verified Inline Citations
              </div>
              <h2 className="text-2xl sm:text-3xl font-bold tracking-tight text-white mb-2">
                Delaware Oncology Trial Navigator
              </h2>
              <p className="text-sm text-slate-300 leading-relaxed mb-6">
                Ask plain-English questions across{' '}
                <strong className="text-white">{stats?.totals?.trials?.toLocaleString() || '10,980'} clinical trials</strong>{' '}
                ({stats?.totals?.de_trials?.toLocaleString() || '1,107'} in Delaware),{' '}
                <strong className="text-white">{stats?.totals?.pubmed_articles?.toLocaleString() || '937'} PubMed articles</strong>,{' '}
                <strong className="text-white">{stats?.totals?.fda_drugs || 20} openFDA oncology drug labels + FAERS reports</strong>, and{' '}
                <strong className="text-white">NCI/CDC county cancer statistics</strong>.
              </p>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {EXAMPLE_QUESTIONS.map((ex, i) => (
                  <button
                    key={i}
                    onClick={() => sendMessage(ex.q)}
                    className="text-left p-3.5 rounded-xl border transition hover:border-cyan-500/45 hover:bg-slate-800/40 cursor-pointer group"
                    style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}
                  >
                    <div className="text-[10px] mono uppercase tracking-wider text-cyan-400 mb-1">
                      {ex.label}
                    </div>
                    <div className="text-xs text-slate-200 group-hover:text-white leading-snug">
                      {ex.q}
                    </div>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="max-w-3xl mx-auto space-y-5">
              {messages.map((msg, i) => (
                <div key={i} className="animate-fade-up">
                  {msg.role === 'user' ? (
                    <div className="flex justify-end">
                      <div className="max-w-[82%] rounded-2xl rounded-tr-sm px-4 py-2.5 bg-cyan-600/25 border border-cyan-500/35 text-sm text-white">
                        {msg.text}
                      </div>
                    </div>
                  ) : (
                    <div className="flex items-start gap-3">
                      <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-cyan-500 to-teal-600 flex items-center justify-center text-xs font-bold text-slate-950 shrink-0 mt-0.5">
                        TS
                      </div>
                      <div className="flex-1 min-w-0">
                        <div
                          className="rounded-2xl rounded-tl-sm px-5 py-4 border"
                          style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}
                        >
                          {msg.text ? (
                            <div className="prose-clinical">
                              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                                {msg.text}
                              </ReactMarkdown>
                            </div>
                          ) : (
                            <div className="flex items-center gap-1.5 py-1">
                              <span className="typing-dot w-2 h-2 rounded-full bg-cyan-400" />
                              <span className="typing-dot w-2 h-2 rounded-full bg-cyan-400" />
                              <span className="typing-dot w-2 h-2 rounded-full bg-cyan-400" />
                              <span className="text-xs text-slate-400 ml-2">
                                Searching hybrid FTS5 + vector index...
                              </span>
                            </div>
                          )}
                        </div>

                        {/* Metadata & Citation Strip */}
                        {(msg.sources?.length > 0 || msg.grounding) && (
                          <div className="mt-2.5 space-y-2 pl-1">
                            {msg.sources?.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="text-[11px] text-slate-400 mr-1">Sources:</span>
                                {msg.sources.slice(0, 8).map((s, idx) => (
                                  <SourcePill key={idx} source={s} onOpenTrial={onOpenTrial} />
                                ))}
                              </div>
                            )}
                            <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-400 mono">
                              {msg.retrievalMs !== undefined && (
                                <span className="inline-flex items-center gap-1">
                                  <Clock className="w-3 h-3 text-cyan-400" />
                                  retrieval {msg.retrievalMs}ms
                                  {msg.totalTime ? ` · total ${msg.totalTime}s` : ''}
                                </span>
                              )}
                              {msg.grounding && (
                                <span className="inline-flex items-center gap-1 text-emerald-300">
                                  <ShieldCheck className="w-3 h-3" />
                                  {Math.round(msg.grounding.citation_precision * 100)}% verified citations · {msg.grounding.provider}
                                </span>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              ))}
              <div ref={endRef} />
            </div>
          )}
        </div>

        {/* Input Composer */}
        <div
          className="px-4 sm:px-6 py-3.5 border-t"
          style={{ borderColor: 'var(--border)', background: 'var(--bg-secondary)' }}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault()
              sendMessage()
            }}
            className="max-w-3xl mx-auto flex gap-2.5"
          >
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={loading}
              placeholder="Ask about Delaware cancer trials, eligibility, biomarkers, or FDA drug safety..."
              className="flex-1 rounded-xl px-4 py-3 text-sm text-white placeholder-slate-400 border outline-none transition focus:border-cyan-500/70"
              style={{ background: 'var(--bg-input)', borderColor: 'var(--border)' }}
            />
            <button
              type="submit"
              disabled={loading || !input.trim()}
              className="px-5 py-3 rounded-xl bg-cyan-600 hover:bg-cyan-500 disabled:bg-slate-800 disabled:text-slate-500 text-white font-semibold text-sm inline-flex items-center gap-1.5 transition cursor-pointer disabled:cursor-not-allowed"
            >
              <Send className="w-4 h-4" />
              <span className="hidden sm:inline">Ask</span>
            </button>
          </form>
        </div>
      </div>

      {/* Right Context Rail — Live Matched Trial Cards */}
      <div
        className="hidden xl:flex xl:col-span-4 flex-col h-full border-l overflow-hidden"
        style={{ borderColor: 'var(--border)', background: 'rgba(10, 18, 32, 0.5)' }}
      >
        <div className="px-4 py-3 border-b flex items-center justify-between" style={{ borderColor: 'var(--border)' }}>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Referenced Trials {latestCards.length > 0 ? `(${latestCards.length})` : ''}
          </h3>
          <span className="mono text-[10px] text-slate-400">ZIP {zipCode || '19713'}</span>
        </div>
        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          {latestCards.length === 0 ? (
            <div className="rounded-xl border border-dashed p-5 text-center text-xs text-slate-400 space-y-2" style={{ borderColor: 'var(--border-strong)' }}>
              <p className="text-slate-300 font-medium">Interactive trial cards appear here</p>
              <p>
                Ask a question to inspect matching protocols, recruitment status, biomarker tags, and drive distance from your ZIP code.
              </p>
            </div>
          ) : (
            latestCards.map((card) => (
              <TrialCardMini
                key={card.nct_id}
                card={card}
                onOpenTrial={onOpenTrial}
                isSaved={savedIds.has(card.nct_id)}
                onToggleSave={onToggleSave}
              />
            ))
          )}
        </div>
      </div>
    </div>
  )
}
