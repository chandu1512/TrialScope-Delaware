import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  Send,
  SlidersHorizontal,
  MapPin,
  Bookmark,
  BookmarkCheck,
  ExternalLink,
  RotateCcw,
  ArrowUpRight,
  Mic,
  MicOff,
  Volume2,
  Square,
} from 'lucide-react'
import { api, formatShortUtc, statusMeta } from '../api'
import { getSpeechRecognition, isTtsSupported, speakText, stopSpeaking } from '../utils/voice'

const EXAMPLE_QUESTIONS = [
  'Are there breast cancer trials recruiting near Newark, Delaware?',
  'Which recruiting trials focus on triple-negative breast cancer?',
  'What are the known side effects of pembrolizumab (Keytruda)?',
  'How do cancer mortality rates compare across Delaware counties?',
  'Which clinical trials is Helen F. Graham Cancer Center running?',
  'Are there KRAS G12C lung cancer trials in DE, PA, MD, or NJ?',
]

function SourceLink({ source, onOpenTrial }) {
  const styles = {
    trial: 'bg-[#e6f1f1] text-[#0d5c63] border-[#b6d6d8] hover:bg-[#d8eaea]',
    pubmed: 'bg-[#eef0f7] text-[#394878] border-[#c9d0e4] hover:bg-[#e1e5f2]',
    fda: 'bg-[#fbf3e3] text-[#8c5a13] border-[#e8cfa0] hover:bg-[#f6e8cc]',
    epidemiology: 'bg-[#eaf4ef] text-[#1f6f4a] border-[#b9dccb] hover:bg-[#dceee5]',
  }
  const cls = styles[source.type] || styles.trial
  const label =
    source.type === 'trial'
      ? source.id
      : source.type === 'pubmed'
      ? `PMID ${source.id}`
      : source.type === 'fda'
      ? `FDA: ${source.id}`
      : source.id

  if (source.type === 'trial') {
    return (
      <button
        onClick={() => onOpenTrial(source.id)}
        title={source.title}
        className={`mono text-[11px] px-2 py-0.5 rounded border transition cursor-pointer ${cls}`}
      >
        {label}
      </button>
    )
  }
  return (
    <a
      href={source.url}
      target="_blank"
      rel="noreferrer"
      title={source.title}
      className={`mono text-[11px] px-2 py-0.5 rounded border transition inline-flex items-center gap-1 ${cls}`}
    >
      {label}
    </a>
  )
}

function ReferencedTrialCard({ card, snapshotDate, onOpenTrial, isSaved, onToggleSave }) {
  const st = statusMeta(card.status)
  return (
    <article className="surface-card rounded-lg p-3.5 flex flex-col gap-2 transition hover:border-[#b6d6d8]">
      <div className="flex items-start justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            onClick={() => onOpenTrial(card.nct_id)}
            className="mono text-[11px] font-medium text-[#0d5c63] hover:underline cursor-pointer"
          >
            {card.nct_id}
          </button>
          <span className={`text-[10px] px-1.5 py-0.5 rounded border ${st.cls}`}>{st.label}</span>
          {card.has_de_site && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-[#eaf4ef] text-[#1f6f4a] border border-[#b9dccb]">
              {/\bDelaware\b/i.test(card.top_sites?.[0] || card.nearest_site || '') ? 'DE' : 'Also in DE'}
            </span>
          )}
        </div>
        <button
          onClick={() => onToggleSave(card)}
          className="text-[#66727f] hover:text-[#0d5c63] cursor-pointer shrink-0"
          title={isSaved ? 'Saved' : 'Save trial'}
        >
          {isSaved ? <BookmarkCheck className="w-4 h-4 text-[#0d5c63]" /> : <Bookmark className="w-4 h-4" />}
        </button>
      </div>

      <button
        onClick={() => onOpenTrial(card.nct_id)}
        className="text-left text-[13px] font-medium text-[#182026] leading-snug line-clamp-2 hover:text-[#0d5c63] transition cursor-pointer"
      >
        {card.title}
      </button>

      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11.5px] text-[#5a6672]">
        <span>{card.phase}</span>
        {card.distance_miles !== null && card.distance_miles !== undefined && (
          <span className="mono text-[#0d5c63] font-medium">{card.distance_miles} mi</span>
        )}
        {(card.top_sites?.[0] || card.nearest_site) && (
          <span className="inline-flex items-center gap-1 truncate max-w-full">
            <MapPin className="w-3 h-3 shrink-0" />
            <span className="truncate">{card.top_sites?.[0] || card.nearest_site}</span>
            {card.top_sites?.length > 1 && (
              <span className="mono text-[10px] text-[#66727f] shrink-0">+{card.top_sites.length - 1}</span>
            )}
          </span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10.5px] mono text-[#66727f]">
        <span className={card.checked_live ? 'text-[#1f6f4a]' : 'text-[#8c5a13]'}>
          {card.checked_live && card.checked_live_at
            ? `Checked live at ${formatShortUtc(card.checked_live_at)}`
            : `Not checked live, data from ${snapshotDate || card.last_updated || 'snapshot'}`}
        </span>
        {card.last_updated && <span>· Updated {card.last_updated}</span>}
      </div>

      <div className="flex items-center justify-between pt-2 border-t text-[11.5px]" style={{ borderColor: 'var(--border)' }}>
        <button
          onClick={() => onOpenTrial(card.nct_id)}
          className="text-[#0d5c63] hover:underline font-medium cursor-pointer"
        >
          Read protocol
        </button>
        <a
          href={card.url}
          target="_blank"
          rel="noreferrer"
          className="text-[#66727f] hover:text-[#182026] inline-flex items-center gap-0.5"
        >
          ClinicalTrials.gov <ExternalLink className="w-3 h-3" />
        </a>
      </div>
    </article>
  )
}

export default function NavigatorTab({ stats, evals, onOpenTrial, onNavigateTab, savedIds, onToggleSave }) {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [showFilters, setShowFilters] = useState(false)
  const [deOnly, setDeOnly] = useState(false)
  const [recruitingOnly, setRecruitingOnly] = useState(false)
  const [cancerFilter, setCancerFilter] = useState('')
  const [zipCode, setZipCode] = useState('19713')
  const [latestCards, setLatestCards] = useState([])
  const [voiceMode, setVoiceMode] = useState(false)
  const [listening, setListening] = useState(false)
  const [speakingIdx, setSpeakingIdx] = useState(null)
  const [voiceError, setVoiceError] = useState('')
  const endRef = useRef(null)
  const recognitionRef = useRef(null)
  const voiceModeRef = useRef(false)
  const spokenTextRef = useRef('')

  const sttSupported = Boolean(getSpeechRecognition())
  const ttsSupported = isTtsSupported()

  useEffect(() => {
    voiceModeRef.current = voiceMode
  }, [voiceMode])

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  useEffect(() => {
    return () => {
      try {
        recognitionRef.current?.stop()
      } catch {
        // ignore
      }
      stopSpeaking()
    }
  }, [])

  const stopAllVoice = () => {
    try {
      recognitionRef.current?.stop()
    } catch {
      // ignore
    }
    setListening(false)
    stopSpeaking()
    setSpeakingIdx(null)
  }

  const toggleSpeakMessage = (idx, text) => {
    if (speakingIdx === idx) {
      stopSpeaking()
      setSpeakingIdx(null)
      return
    }
    setVoiceError('')
    speakText(text, {
      onStart: () => setSpeakingIdx(idx),
      onEnd: () => setSpeakingIdx((curr) => (curr === idx ? null : curr)),
      onError: (msg) => setVoiceError(msg),
    })
  }

  const startListening = () => {
    const Recognition = getSpeechRecognition()
    if (!Recognition) {
      setVoiceError('Voice input works best in Chrome, Edge, or Safari.')
      return
    }
    stopSpeaking()
    setSpeakingIdx(null)
    setVoiceError('')

    try {
      const rec = new Recognition()
      rec.lang = 'en-US'
      rec.continuous = false
      rec.interimResults = true
      spokenTextRef.current = ''

      rec.onstart = () => setListening(true)
      rec.onresult = (event) => {
        let transcript = ''
        for (let i = 0; i < event.results.length; i += 1) {
          transcript += event.results[i][0].transcript
        }
        spokenTextRef.current = transcript.trim()
        setInput(transcript)
      }
      rec.onerror = (event) => {
        if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
          setVoiceError('Microphone access was blocked. Please allow mic permission in your browser.')
        } else if (event.error !== 'no-speech' && event.error !== 'aborted') {
          setVoiceError('Could not capture voice input. Try again.')
        }
        setListening(false)
      }
      rec.onend = () => {
        setListening(false)
        const finalText = spokenTextRef.current
        spokenTextRef.current = ''
        if (finalText && voiceModeRef.current) {
          sendMessage(finalText)
        }
      }

      recognitionRef.current = rec
      rec.start()
    } catch {
      setVoiceError('Could not start microphone listening.')
      setListening(false)
    }
  }

  const toggleListening = () => {
    if (listening) {
      try {
        recognitionRef.current?.stop()
      } catch {
        // ignore
      }
      setListening(false)
    } else {
      startListening()
    }
  }

  const toggleVoiceMode = () => {
    const next = !voiceMode
    setVoiceMode(next)
    setVoiceError('')
    if (next) {
      if (sttSupported) startListening()
      else if (!ttsSupported) setVoiceError('Voice mode is not supported in this browser.')
    } else {
      stopAllVoice()
    }
  }

  const sendMessage = async (presetText) => {
    const question = (presetText ?? input).trim()
    if (!question || loading) return
    stopSpeaking()
    setSpeakingIdx(null)
    setVoiceError('')
    setInput('')

    const history = messages.slice(-6).map((m) => ({ role: m.role, content: m.text }))
    const assistantIdx = messages.length + 1
    let fullText = ''

    setMessages((prev) => [
      ...prev,
      { role: 'user', text: question },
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
            setLatestCards(meta.trial_cards || [])
            setMessages((prev) =>
              prev.map((m, i) =>
                i === assistantIdx
                  ? { ...m, sources: meta.sources || [], retrievalMs: meta.retrieval_time_ms }
                  : m
              )
            )
          },
          onToken: (tok) => {
            fullText += tok
            setMessages((prev) =>
              prev.map((m, i) => (i === assistantIdx ? { ...m, text: m.text + tok } : m))
            )
          },
          onDone: (done) => {
            setMessages((prev) =>
              prev.map((m, i) =>
                i === assistantIdx
                  ? { ...m, streaming: false, grounding: done.grounding, totalTime: done.total_time_s }
                  : m
              )
            )
            if (voiceModeRef.current && isTtsSupported() && fullText.trim()) {
              speakText(fullText, {
                onStart: () => setSpeakingIdx(assistantIdx),
                onEnd: () => setSpeakingIdx((curr) => (curr === assistantIdx ? null : curr)),
              })
            }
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
                text: `We couldn't reach the search service right now (${err.message}). Please check that the backend server is running.`,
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
      {/* Main Column */}
      <div className="xl:col-span-8 flex flex-col min-h-0 h-full overflow-hidden">
        {/* Quiet Filter Toolbar */}
        <div
          className="px-4 sm:px-7 py-2 border-b flex flex-wrap items-center justify-between gap-2"
          style={{ borderColor: 'var(--border)', background: 'var(--bg-subtle)' }}
        >
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setShowFilters((v) => !v)}
              className="inline-flex items-center gap-1.5 text-[12px] font-medium px-2.5 py-1 rounded border bg-white text-[#43505c] hover:text-[#182026] cursor-pointer"
              style={{ borderColor: 'var(--border-strong)' }}
            >
              <SlidersHorizontal className="w-3.5 h-3.5" /> Narrow results
            </button>
            <button
              onClick={() => setDeOnly((v) => !v)}
              className={`text-[12px] px-2.5 py-1 rounded border transition cursor-pointer ${
                deOnly
                  ? 'bg-[#eaf4ef] border-[#1f6f4a] text-[#1f6f4a] font-medium'
                  : 'bg-white border-[#d6d2c8] text-[#43505c] hover:border-[#b8b2a5]'
              }`}
            >
              Delaware only
            </button>
            <button
              onClick={() => setRecruitingOnly((v) => !v)}
              className={`text-[12px] px-2.5 py-1 rounded border transition cursor-pointer ${
                recruitingOnly
                  ? 'bg-[#e6f1f1] border-[#0d5c63] text-[#0d5c63] font-medium'
                  : 'bg-white border-[#d6d2c8] text-[#43505c] hover:border-[#b8b2a5]'
              }`}
            >
              Recruiting only
            </button>
            {(showFilters || cancerFilter) && (
              <>
                <select
                  value={cancerFilter}
                  onChange={(e) => setCancerFilter(e.target.value)}
                  className="text-[12px] px-2.5 py-1 rounded border bg-white text-[#182026] outline-none"
                  style={{ borderColor: 'var(--border-strong)' }}
                >
                  <option value="">All cancers</option>
                  {['Breast', 'Lung', 'Colorectal', 'Prostate', 'Melanoma', 'Pancreatic', 'Ovarian', 'Leukemia', 'Lymphoma', 'Bladder', 'Kidney', 'Brain', 'Pediatric'].map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                <input
                  value={zipCode}
                  onChange={(e) => setZipCode(e.target.value.slice(0, 5))}
                  placeholder="ZIP"
                  aria-label="ZIP code for distance"
                  className="w-20 mono text-[12px] px-2 py-1 rounded border bg-white text-[#182026] outline-none"
                  style={{ borderColor: 'var(--border-strong)' }}
                />
              </>
            )}
          </div>
          <div className="flex items-center gap-2">
            {(sttSupported || ttsSupported) && (
              <button
                onClick={toggleVoiceMode}
                title="When on, voice input sends automatically and answers are read aloud"
                className={`inline-flex items-center gap-1.5 text-[12px] px-2.5 py-1 rounded border transition cursor-pointer ${
                  voiceMode
                    ? 'bg-[#0d5c63] border-[#0d5c63] text-white font-medium'
                    : 'bg-white border-[#d6d2c8] text-[#43505c] hover:border-[#b8b2a5]'
                }`}
              >
                <Volume2 className="w-3.5 h-3.5" />
                <span>Voice mode{voiceMode ? ' on' : ''}</span>
              </button>
            )}
            {messages.length > 0 && (
              <button
                onClick={() => {
                  stopAllVoice()
                  setMessages([])
                  setLatestCards([])
                }}
                className="inline-flex items-center gap-1 text-[12px] text-[#5a6672] hover:text-[#182026] cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" /> Start over
              </button>
            )}
          </div>
        </div>

        {/* Scrollable Area */}
        <div className="flex-1 overflow-y-auto px-4 sm:px-7 py-5">
          {messages.length === 0 ? (
            <div className="max-w-2xl mx-auto py-2 sm:py-3 animate-fade-up">
              <p className="text-[11.5px] font-medium uppercase tracking-wider text-[#0d5c63] mb-1.5">
                Delaware & Mid-Atlantic Oncology
              </p>
              <h1 className="font-editorial text-[28px] sm:text-[32px] font-semibold tracking-tight text-[#182026] leading-[1.15] mb-2">
                Find clinical trials you can actually read and bring to your doctor.
              </h1>
              <p className="text-[13.5px] text-[#43505c] leading-relaxed mb-3.5">
                Search across{' '}
                <span className="font-semibold text-[#182026]">
                  {stats?.totals?.trials?.toLocaleString() || '10,980'} clinical studies
                </span>{' '}
                ({stats?.totals?.de_trials?.toLocaleString() || '1,107'} with Delaware sites),{' '}
                {stats?.totals?.pubmed_articles?.toLocaleString() || '937'} PubMed papers,{' '}
                {stats?.totals?.fda_drugs || 20} FDA drug safety profiles, and county-level NCI/CDC cancer data. Every answer links directly to its source.
              </p>

              {/* Real data freshness line (separate from build time) */}
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] text-[#5a6672] mono mb-3">
                <span>
                  Last sync:{' '}
                  <strong className="font-medium text-[#182026]">
                    {stats?.last_sync_at ? formatShortUtc(stats.last_sync_at) : 'unknown'}
                  </strong>
                </span>
                <span>·</span>
                <span>
                  Newest trial update:{' '}
                  <strong className={`font-medium ${stats?.is_stale ? 'text-[#9c2f2f]' : 'text-[#1f6f4a]'}`}>
                    {stats?.newest_trial_update || 'unknown'}
                  </strong>
                  {stats?.data_age_days !== null && stats?.data_age_days !== undefined
                    ? ` (${stats.data_age_days}d ago)`
                    : ''}
                </span>
              </div>

              {/* Source-retrieval benchmark strip (NOT clinical answer or eligibility accuracy) */}
              {(() => {
                const m = evals?.metrics
                const total = evals?.total_cases || 30
                const hit5 = evals?.cases ? evals.cases.filter((c) => c.hit_at_5).length : null
                const recallPct = m ? `${(m.recall_at_5 * 100).toFixed(1).replace(/\.0$/, '')}%` : '—'
                const citePct = m ? `${Math.round(m.citation_precision * 100)}%` : '—'
                return (
                  <div
                    className="grid grid-cols-2 sm:grid-cols-4 rounded-lg border bg-white divide-y sm:divide-y-0 sm:divide-x mb-3.5 overflow-hidden"
                    style={{ borderColor: 'var(--border)' }}
                  >
                    <div className="px-3 py-2" style={{ borderColor: 'var(--border)' }}>
                      <div className="text-[10.5px] text-[#66727f]">Source retrieval @5</div>
                      <div className="mono text-[16px] font-semibold text-[#1f6f4a] leading-tight">
                        {recallPct}
                      </div>
                      {hit5 !== null && (
                        <div className="text-[10.5px] text-[#5a6672] mt-0.5">
                          doc in top 5 ({hit5}/{total}) · not clinical accuracy
                        </div>
                      )}
                    </div>
                    <div className="px-3 py-2" style={{ borderColor: 'var(--border)' }}>
                      <div className="text-[10.5px] text-[#66727f]">MRR</div>
                      <div className="mono text-[16px] font-semibold text-[#182026] leading-tight">
                        {m ? m.mrr.toFixed(3) : '—'}
                      </div>
                      <div className="text-[10.5px] text-[#5a6672] mt-0.5">mean reciprocal rank</div>
                    </div>
                    <div className="px-3 py-2" style={{ borderColor: 'var(--border)' }}>
                      <div className="text-[10.5px] text-[#66727f]">Citation check</div>
                      <div className="mono text-[16px] font-semibold text-[#0d5c63] leading-tight">
                        {citePct}
                      </div>
                      <div className="text-[10.5px] text-[#5a6672] mt-0.5">verified inline</div>
                    </div>
                    <div className="px-3 py-2" style={{ borderColor: 'var(--border)' }}>
                      <div className="text-[10.5px] text-[#66727f]">Median search</div>
                      <div className="mono text-[16px] font-semibold text-[#182026] leading-tight">
                        {m ? `${m.latency_p50_ms} ms` : '—'}
                      </div>
                      <div className="text-[10.5px] text-[#5a6672] mt-0.5">
                        {m ? `p95 ${m.latency_p95_ms} ms` : 'retrieval latency'}
                      </div>
                    </div>
                  </div>
                )
              })()}

              {/* Direct entry points to Matcher, Citation Checker & Eval Benchmark */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 mb-3.5">
                <button
                  type="button"
                  onClick={() => onNavigateTab?.('matcher')}
                  className="text-left rounded-lg border bg-white px-3 py-2.5 transition hover:border-[#0d5c63] cursor-pointer group"
                  style={{ borderColor: 'var(--border)' }}
                >
                  <div className="text-[12px] font-semibold text-[#182026] group-hover:text-[#0d5c63] flex items-center justify-between">
                    <span>Eligibility matcher</span>
                    <ArrowUpRight className="w-3.5 h-3.5 text-[#8c96a0] group-hover:text-[#0d5c63]" />
                  </div>
                  <p className="text-[11.5px] text-[#5a6672] leading-snug mt-0.5">
                    7-criterion screening by age, markers, stage & ZIP radius.
                  </p>
                </button>
                <button
                  type="button"
                  onClick={() => onNavigateTab?.('evals')}
                  className="text-left rounded-lg border bg-white px-3 py-2.5 transition hover:border-[#0d5c63] cursor-pointer group"
                  style={{ borderColor: 'var(--border)' }}
                >
                  <div className="text-[12px] font-semibold text-[#182026] group-hover:text-[#0d5c63] flex items-center justify-between">
                    <span>Citation checker</span>
                    <ArrowUpRight className="w-3.5 h-3.5 text-[#8c96a0] group-hover:text-[#0d5c63]" />
                  </div>
                  <p className="text-[11.5px] text-[#5a6672] leading-snug mt-0.5">
                    Verifies every NCT, PMID, FDA & DE-SCP ID against sources.
                  </p>
                </button>
                <button
                  type="button"
                  onClick={() => onNavigateTab?.('evals')}
                  className="text-left rounded-lg border bg-white px-3 py-2.5 transition hover:border-[#0d5c63] cursor-pointer group"
                  style={{ borderColor: 'var(--border)' }}
                >
                  <div className="text-[12px] font-semibold text-[#182026] group-hover:text-[#0d5c63] flex items-center justify-between">
                    <span>30-case eval suite</span>
                    <ArrowUpRight className="w-3.5 h-3.5 text-[#8c96a0] group-hover:text-[#0d5c63]" />
                  </div>
                  <p className="text-[11.5px] text-[#5a6672] leading-snug mt-0.5">
                    Inspectable Recall@5, MRR & latency run in CI.
                  </p>
                </button>
              </div>

              <div className="border-t pt-3" style={{ borderColor: 'var(--border)' }}>
                <p className="text-[11.5px] font-medium text-[#66727f] mb-1.5">Common questions</p>
                <div className="divide-y rounded-lg border bg-white" style={{ borderColor: 'var(--border)' }}>
                  {EXAMPLE_QUESTIONS.map((q, i) => (
                    <button
                      key={i}
                      onClick={() => sendMessage(q)}
                      className="w-full text-left px-3.5 py-2 text-[13px] text-[#182026] hover:bg-[#f6f4ef] flex items-center justify-between gap-3 transition cursor-pointer group"
                    >
                      <span>{q}</span>
                      <ArrowUpRight className="w-3.5 h-3.5 text-[#8c96a0] group-hover:text-[#0d5c63] shrink-0 transition" />
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="max-w-3xl mx-auto space-y-6">
              {messages.map((msg, i) => (
                <div key={i} className="animate-fade-up">
                  {msg.role === 'user' ? (
                    <div className="border-l-2 border-[#0d5c63] pl-4 py-1">
                      <div className="text-[11px] font-medium text-[#66727f] mb-0.5">Your question</div>
                      <div className="text-[15px] font-medium text-[#182026]">{msg.text}</div>
                    </div>
                  ) : (
                    <div className="surface-card rounded-lg px-5 py-4">
                      {msg.text ? (
                        <div className="prose-clinical">
                          <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.text}</ReactMarkdown>
                        </div>
                      ) : (
                        <div className="flex items-center gap-1.5 py-1.5">
                          <span className="typing-dot w-1.5 h-1.5 rounded-full bg-[#0d5c63]" />
                          <span className="typing-dot w-1.5 h-1.5 rounded-full bg-[#0d5c63]" />
                          <span className="typing-dot w-1.5 h-1.5 rounded-full bg-[#0d5c63]" />
                          <span className="text-[12.5px] text-[#66727f] ml-2">
                            Checking trials, FDA labels, and published research...
                          </span>
                        </div>
                      )}

                      {(msg.sources?.length > 0 || msg.grounding) && (
                        <div className="mt-4 pt-3 border-t space-y-2" style={{ borderColor: 'var(--border)' }}>
                          {msg.sources?.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-[11.5px] text-[#66727f] mr-1">Cited sources:</span>
                              {msg.sources.map((s, idx) => (
                                <SourceLink key={idx} source={s} onOpenTrial={onOpenTrial} />
                              ))}
                            </div>
                          )}
                          {msg.grounding && (
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div
                                className="text-[11px] text-[#66727f] mono"
                                title={msg.grounding.safety_note || ''}
                              >
                                {msg.grounding.verified_ids.length}/{msg.grounding.cited_ids.length || msg.sources.length} citations matched source records
                                {msg.retrievalMs !== undefined ? ` · ${msg.retrievalMs} ms` : ''}
                                {msg.grounding.provider === 'extractive_fallback'
                                  ? ' · grounded summary mode'
                                  : ` · ${msg.grounding.provider} (${msg.grounding.model})`}
                                {msg.grounding.provider === 'extractive_fallback' && msg.grounding.safety_note?.includes('Fallback used')
                                  ? ` · ${msg.grounding.safety_note.split('Fallback used ')[1]}`
                                  : ''}
                              </div>
                              {ttsSupported && !msg.streaming && msg.text && (
                                <button
                                  type="button"
                                  onClick={() => toggleSpeakMessage(i, msg.text)}
                                  className={`inline-flex items-center gap-1 text-[11.5px] font-medium px-2 py-0.5 rounded border transition cursor-pointer ${
                                    speakingIdx === i
                                      ? 'bg-[#e6f1f1] border-[#0d5c63] text-[#0d5c63]'
                                      : 'bg-white border-[#dad6cc] text-[#43505c] hover:border-[#0d5c63] hover:text-[#0d5c63]'
                                  }`}
                                >
                                  {speakingIdx === i ? (
                                    <><Square className="w-3 h-3 fill-current" /> Stop</>
                                  ) : (
                                    <><Volume2 className="w-3 h-3" /> Listen</>
                                  )}
                                </button>
                              )}
                            </div>
                          )}
                          {msg.grounding?.live_status_note && (
                            <div
                              className={`text-[11px] mono ${
                                msg.grounding.checked_live ? 'text-[#1f6f4a]' : 'text-[#8c5a13]'
                              }`}
                            >
                              {msg.grounding.checked_live && msg.grounding.checked_live_at
                                ? `Checked live at ${formatShortUtc(msg.grounding.checked_live_at)} on ClinicalTrials.gov`
                                : msg.grounding.live_status_note}
                            </div>
                          )}
                          {msg.grounding?.safety_note &&
                            /(Warning:|Removed |flagged|Dropped )/i.test(msg.grounding.safety_note) && (
                              <div
                                className="rounded-md px-2.5 py-1.5 border text-[11.5px] leading-snug"
                                style={{
                                  background: 'var(--ochre-soft)',
                                  borderColor: 'var(--ochre-border)',
                                  color: '#7a4f10',
                                }}
                              >
                                <strong className="font-semibold">Safety check:</strong>{' '}
                                {msg.grounding.safety_note}
                              </div>
                            )}
                        </div>
                      )}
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
          className="px-4 sm:px-7 py-3 border-t"
          style={{ borderColor: 'var(--border)', background: 'var(--bg-surface)' }}
        >
          {(listening || speakingIdx !== null || voiceError) && (
            <div className="max-w-3xl mx-auto mb-2 flex items-center justify-between gap-2 text-[12px] px-3 py-1.5 rounded-md border"
              style={{
                background: voiceError ? 'var(--brick-soft)' : listening ? '#fbeef0' : 'var(--accent-soft)',
                borderColor: voiceError ? 'var(--brick-border)' : listening ? '#e5bdbd' : 'var(--accent-border)',
                color: voiceError ? 'var(--brick)' : listening ? '#9c2f2f' : 'var(--accent)',
              }}
            >
              <span className="inline-flex items-center gap-2">
                {listening && <span className="w-2 h-2 rounded-full bg-[#9c2f2f] animate-pulse" />}
                {voiceError
                  ? voiceError
                  : listening
                  ? 'Listening… speak your question clearly, then pause to finish.'
                  : 'Reading answer aloud…'}
              </span>
              {(listening || speakingIdx !== null) && (
                <button
                  type="button"
                  onClick={stopAllVoice}
                  className="text-[11.5px] font-medium underline cursor-pointer shrink-0"
                >
                  Stop
                </button>
              )}
            </div>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault()
              sendMessage()
            }}
            className="max-w-3xl mx-auto flex gap-2"
          >
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={loading}
              placeholder={listening ? 'Listening…' : 'Ask about a cancer type, hospital, biomarker, or drug...'}
              className="flex-1 rounded-md px-3.5 py-2.5 text-[14px] text-[#182026] placeholder-[#828c96] border outline-none transition focus:border-[#0d5c63]"
              style={{ background: 'var(--bg-page)', borderColor: listening ? '#9c2f2f' : 'var(--border-strong)' }}
            />
            {sttSupported && (
              <button
                type="button"
                onClick={toggleListening}
                disabled={loading}
                aria-label={listening ? 'Stop listening' : 'Speak your question'}
                title={listening ? 'Stop listening' : 'Speak your question'}
                className={`px-3 py-2.5 rounded-md border inline-flex items-center justify-center transition cursor-pointer disabled:opacity-50 ${
                  listening
                    ? 'bg-[#9c2f2f] border-[#9c2f2f] text-white'
                    : 'bg-white border-[#cbc6ba] text-[#43505c] hover:border-[#0d5c63] hover:text-[#0d5c63]'
                }`}
              >
                {listening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
              </button>
            )}
            <button
              type="submit"
              disabled={loading || !input.trim()}
              className="px-4 py-2.5 rounded-md bg-[#0d5c63] hover:bg-[#09454b] disabled:bg-[#d8d5cc] disabled:text-[#7c848c] text-white font-medium text-[13.5px] inline-flex items-center gap-1.5 transition cursor-pointer disabled:cursor-not-allowed"
            >
              <Send className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Search</span>
            </button>
          </form>
        </div>
      </div>

      {/* Right Reading Rail — Referenced Trials */}
      <aside
        className="hidden xl:flex xl:col-span-4 flex-col h-full border-l overflow-hidden"
        style={{ borderColor: 'var(--border)', background: 'var(--bg-subtle)' }}
      >
        <div className="px-5 py-3 border-b flex items-center justify-between" style={{ borderColor: 'var(--border)' }}>
          <h2 className="text-[12.5px] font-semibold text-[#182026]">
            Matching studies {latestCards.length > 0 ? `(${latestCards.length})` : ''}
          </h2>
          <span className="mono text-[11px] text-[#66727f]">From ZIP {zipCode || '19713'}</span>
        </div>
        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          {latestCards.length === 0 ? (
            <div className="p-5 rounded-lg border border-dashed text-[12.5px] text-[#5a6672] leading-relaxed" style={{ borderColor: 'var(--border-strong)' }}>
              When you ask a question, matching clinical studies appear here with recruitment status, phase, and approximate distance from your ZIP code.
            </div>
          ) : (
            latestCards.map((card) => (
              <ReferencedTrialCard
                key={card.nct_id}
                card={card}
                snapshotDate={stats?.newest_trial_update}
                onOpenTrial={onOpenTrial}
                isSaved={savedIds.has(card.nct_id)}
                onToggleSave={onToggleSave}
              />
            ))
          )}
        </div>
      </aside>
    </div>
  )
}
