import { useEffect, useState } from 'react'
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  Legend,
} from 'recharts'
import { CheckCircle2, XCircle, ArrowRight } from 'lucide-react'
import { api } from '../api'

function StatBlock({ label, value, note }) {
  return (
    <div className="surface-card rounded-lg p-4">
      <div className="text-[11.5px] text-[#66727f]">{label}</div>
      <div className="mono text-[24px] font-semibold text-[#182026] mt-0.5">{value}</div>
      {note && <div className="text-[11px] text-[#66727f] mt-1">{note}</div>}
    </div>
  )
}

const TOOLTIP_STYLE = {
  background: '#ffffff',
  border: '1px solid #d4d0c6',
  borderRadius: 6,
  fontSize: 12,
  color: '#182026',
  boxShadow: '0 2px 8px rgba(24,32,38,0.08)',
}

export default function EvalsTab({ stats }) {
  const [evals, setEvals] = useState(null)

  useEffect(() => {
    api.evals().then(setEvals).catch(() => {})
  }, [])

  const catData = (evals?.by_category || []).map((c) => ({
    category: c.category,
    'Recall@5 (%)': Math.round(c.recall_at_5 * 100),
    'MRR (%)': Math.round(c.mrr * 100),
  }))

  return (
    <div className="h-full overflow-y-auto px-4 sm:px-7 py-6">
      <div className="max-w-7xl mx-auto space-y-6">
        <div>
          <h1 className="font-editorial text-2xl sm:text-3xl font-semibold text-[#182026] tracking-tight">
            How TrialScope works & measured accuracy
          </h1>
          <p className="text-[13.5px] text-[#5a6672] mt-1 max-w-2xl">
            Every search combines keyword matching, oncology term expansion, and semantic ranking, then checks cited IDs against source records before displaying an answer.
          </p>
        </div>

        {/* Simple editorial pipeline steps */}
        <div className="surface-card rounded-lg p-5">
          <h2 className="text-[13.5px] font-semibold text-[#182026] mb-3.5">Retrieval pipeline</h2>
          <div className="flex flex-col lg:flex-row items-stretch lg:items-center gap-2.5 text-[12px]">
            {[
              { step: '1. Public data', desc: 'ClinicalTrials.gov v2, PubMed, openFDA/FAERS, and NCI/CDC State Cancer Profiles.' },
              { step: '2. Indexing', desc: 'SQLite FTS5 (BM25), 45k bigram TF-IDF, 128-dim LSA vectors, and offline geocoding.' },
              { step: '3. Ranking', desc: 'Reciprocal Rank Fusion with Delaware site, recruiting status, and biomarker weighting.' },
              { step: '4. Verification', desc: 'Groq / Gemini / grounded summary fallback with regex citation verification.' },
            ].map((item, i, arr) => (
              <div key={i} className="flex-1 flex items-center gap-2">
                <div className="flex-1 rounded-md p-3.5 border" style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}>
                  <div className="font-semibold text-[#0d5c63]">{item.step}</div>
                  <p className="text-[11.5px] text-[#43505c] mt-1 leading-relaxed">{item.desc}</p>
                </div>
                {i < arr.length - 1 && <ArrowRight className="w-4 h-4 text-[#a39d91] hidden lg:block shrink-0" />}
              </div>
            ))}
          </div>
        </div>

        {/* Corpus KPIs */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <StatBlock
            label="Clinical trials"
            value={stats?.totals?.trials?.toLocaleString() || '—'}
            note={`${stats?.totals?.de_trials?.toLocaleString() || 0} in DE · ${stats?.totals?.de_recruiting || 0} open`}
          />
          <StatBlock
            label="Indexed passages"
            value={stats?.totals?.chunks?.toLocaleString() || '—'}
            note="Protocols, eligibility, papers, FDA, epi"
          />
          <StatBlock
            label="PubMed / openFDA"
            value={`${stats?.totals?.pubmed_articles || 0} / ${stats?.totals?.fda_drugs || 0}`}
            note="Deduplicated studies & drug labels"
          />
          <StatBlock
            label="Active LLM mode"
            value={(stats?.llm_provider || 'summary').replace('_fallback', '')}
            note="Zero-cost fallback chain"
          />
        </div>

        {evals?.available && (() => {
          const hit5 = evals.cases ? evals.cases.filter((c) => c.hit_at_5).length : null
          const hit10 = evals.cases ? evals.cases.filter((c) => c.hit_at_10).length : null
          const fmtPct = (v) => `${(v * 100).toFixed(1).replace(/\.0$/, '')}%`
          return (
          <>
            <div
              className="rounded-md border px-4 py-2.5 text-[12px] text-[#43505c] leading-relaxed"
              style={{ background: 'var(--bg-subtle)', borderColor: 'var(--border-strong)' }}
            >
              <strong className="font-semibold text-[#182026]">What this measures (and does not):</strong>{' '}
              These {evals.total_cases} curated queries test <strong className="font-medium text-[#182026]">source retrieval</strong> (whether an expected trial, paper, FDA label, or Delaware dataset appears in the top 5 results) and inline citation ID matching. They do <strong className="font-medium text-[#182026]">not</strong> measure end-to-end clinical answer accuracy or patient eligibility validity.
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
              <StatBlock
                label="Retrieval Recall@5"
                value={fmtPct(evals.metrics.recall_at_5)}
                note={hit5 !== null ? `source in top 5 (${hit5}/${evals.total_cases})` : undefined}
              />
              <StatBlock
                label="Retrieval Recall@10"
                value={fmtPct(evals.metrics.recall_at_10)}
                note={hit10 !== null ? `source in top 10 (${hit10}/${evals.total_cases})` : undefined}
              />
              <StatBlock label="MRR" value={evals.metrics.mrr.toFixed(3)} />
              <StatBlock label="NDCG@5" value={evals.metrics.ndcg_at_5.toFixed(3)} />
              <StatBlock label="Citation check" value={fmtPct(evals.metrics.citation_precision)} />
              <StatBlock label="Median latency" value={`${evals.metrics.latency_p50_ms} ms`} note={`p95: ${evals.metrics.latency_p95_ms} ms`} />
            </div>

            <div className="surface-card rounded-lg p-5">
              <h3 className="text-[14px] font-semibold text-[#182026] mb-3">
                Accuracy by question category ({evals.total_cases} test queries)
              </h3>
              <div className="h-60 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={catData} margin={{ top: 8, right: 16, left: -12, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e9e6de" />
                    <XAxis dataKey="category" stroke="#5a6672" fontSize={11} />
                    <YAxis domain={[0, 100]} stroke="#5a6672" fontSize={11} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    <Bar dataKey="Recall@5 (%)" fill="#1f6f4a" radius={[3, 3, 0, 0]} />
                    <Bar dataKey="MRR (%)" fill="#0d5c63" radius={[3, 3, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="surface-card rounded-lg overflow-hidden">
              <div className="px-5 py-3 border-b flex items-center justify-between" style={{ borderColor: 'var(--border)' }}>
                <h3 className="text-[14px] font-semibold text-[#182026]">
                  Benchmark test cases ({evals.total_cases})
                </h3>
                <span className="mono text-[11px] text-[#66727f]">
                  {new Date(evals.run_at).toLocaleDateString()}
                </span>
              </div>
              <div className="overflow-x-auto max-h-96 overflow-y-auto">
                <table className="w-full text-left text-[12px]">
                  <thead className="sticky top-0 bg-[#f1efe9] text-[#43505c] border-b" style={{ borderColor: 'var(--border)' }}>
                    <tr>
                      <th className="px-4 py-2.5 font-medium">Pass</th>
                      <th className="px-4 py-2.5 font-medium">Category</th>
                      <th className="px-4 py-2.5 font-medium">Query</th>
                      <th className="px-4 py-2.5 font-medium">Rank</th>
                      <th className="px-4 py-2.5 font-medium">Time</th>
                      <th className="px-4 py-2.5 font-medium">Top result</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y" style={{ borderColor: 'var(--border)' }}>
                    {evals.cases.map((c) => (
                      <tr key={c.id} className="hover:bg-[#f8f7f4]">
                        <td className="px-4 py-2">
                          {c.hit_at_5 ? (
                            <CheckCircle2 className="w-4 h-4 text-[#1f6f4a]" />
                          ) : (
                            <XCircle className="w-4 h-4 text-[#9c2f2f]" />
                          )}
                        </td>
                        <td className="px-4 py-2 whitespace-nowrap text-[#43505c]">{c.category}</td>
                        <td className="px-4 py-2 text-[#182026] max-w-xs truncate">{c.query}</td>
                        <td className="px-4 py-2 mono text-[#0d5c63]">{c.first_relevant_rank ?? '—'}</td>
                        <td className="px-4 py-2 mono text-[#66727f]">{c.latency_ms} ms</td>
                        <td className="px-4 py-2 text-[#5a6672] max-w-xs truncate">{c.top_result}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
          )
        })()}
      </div>
    </div>
  )
}
