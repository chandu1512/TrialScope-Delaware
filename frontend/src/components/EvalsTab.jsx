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
import { CheckCircle2, XCircle, Cpu, Database, ShieldCheck, Zap, ArrowRight } from 'lucide-react'
import { api } from '../api'

function MetricCard({ label, value, sub, color = 'text-cyan-300' }) {
  return (
    <div className="rounded-xl p-4 border" style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}>
      <div className="text-[11px] uppercase tracking-wider text-slate-400">{label}</div>
      <div className={`mono text-2xl font-bold mt-1 ${color}`}>{value}</div>
      {sub && <div className="text-[11px] text-slate-400 mt-1">{sub}</div>}
    </div>
  )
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
    <div className="h-full overflow-y-auto px-4 sm:px-6 py-6">
      <div className="max-w-7xl mx-auto space-y-6">
        <div>
          <h2 className="text-xl font-bold text-white tracking-tight">
            System Architecture & Automated Evaluation Benchmark
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Transparent engineering metrics executed automatically in CI against a 30-case clinical oncology benchmark.
          </p>
        </div>

        {/* Architecture Flow Diagram */}
        <div className="rounded-2xl p-5 border" style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}>
          <h3 className="text-sm font-semibold text-white mb-4 flex items-center gap-2">
            <Cpu className="w-4 h-4 text-cyan-400" />
            100% Free-Tier Hybrid RAG Pipeline
          </h3>
          <div className="flex flex-col lg:flex-row items-stretch lg:items-center gap-2.5 text-xs">
            {[
              { icon: Database, title: '4 Live Data Sources', desc: 'ClinicalTrials.gov v2 · PubMed · openFDA + FAERS · NCI/CDC State Cancer Profiles' },
              { icon: Zap, title: 'Unified ETL & Index', desc: 'SQLite FTS5 (BM25) + 45k Bigram TF-IDF + 128-d LSA Dense + Geo Coordinates' },
              { icon: Cpu, title: 'Hybrid RRF Reranker', desc: 'Reciprocal Rank Fusion + Oncology Synonyms + Metadata/Status/DE Boosting' },
              { icon: ShieldCheck, title: 'Grounded Generation', desc: 'Groq Llama 3.3 70B / Gemini 2.5 Flash / Extractive Fallback + Citation Verifier' },
            ].map((step, i, arr) => (
              <div key={i} className="flex-1 flex items-center gap-2.5">
                <div className="flex-1 rounded-xl p-3.5 bg-slate-900/80 border border-slate-700/70 space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-cyan-300">
                    <step.icon className="w-3.5 h-3.5" /> {step.title}
                  </div>
                  <p className="text-[11px] text-slate-300 leading-relaxed">{step.desc}</p>
                </div>
                {i < arr.length - 1 && <ArrowRight className="w-4 h-4 text-slate-500 hidden lg:block shrink-0" />}
              </div>
            ))}
          </div>
        </div>

        {/* Live Corpus KPIs */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <MetricCard
            label="Clinical Trials"
            value={stats?.totals?.trials?.toLocaleString() || '—'}
            sub={`${stats?.totals?.de_trials?.toLocaleString() || 0} DE · ${stats?.totals?.de_recruiting || 0} recruiting`}
            color="text-cyan-300"
          />
          <MetricCard
            label="Semantic Chunks"
            value={stats?.totals?.chunks?.toLocaleString() || '—'}
            sub="Trials, Eligibility, PubMed, FDA, Epi"
            color="text-emerald-300"
          />
          <MetricCard
            label="PubMed + openFDA"
            value={`${stats?.totals?.pubmed_articles || 0} / ${stats?.totals?.fda_drugs || 0}`}
            sub="Deduplicated papers & FAERS profiles"
            color="text-violet-300"
          />
          <MetricCard
            label="LLM Provider"
            value={(stats?.llm_provider || 'fallback').replace('_fallback', '')}
            sub="Zero-cost automatic fallback chain"
            color="text-amber-300"
          />
        </div>

        {/* Benchmark Scorecard */}
        {evals?.available && (
          <>
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
              <MetricCard label="Recall@5" value={`${Math.round(evals.metrics.recall_at_5 * 100)}%`} color="text-emerald-300" />
              <MetricCard label="Recall@10" value={`${Math.round(evals.metrics.recall_at_10 * 100)}%`} color="text-emerald-300" />
              <MetricCard label="MRR" value={evals.metrics.mrr.toFixed(3)} color="text-cyan-300" />
              <MetricCard label="NDCG@5" value={evals.metrics.ndcg_at_5.toFixed(3)} color="text-cyan-300" />
              <MetricCard label="Citation Prec." value={`${Math.round(evals.metrics.citation_precision * 100)}%`} color="text-violet-300" />
              <MetricCard label="Latency p50/p95" value={`${evals.metrics.latency_p50_ms}ms`} sub={`p95: ${evals.metrics.latency_p95_ms}ms`} color="text-amber-300" />
            </div>

            <div className="rounded-2xl p-5 border" style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}>
              <h3 className="text-sm font-semibold text-white mb-3">Benchmark Performance by Clinical Category</h3>
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={catData} margin={{ top: 8, right: 16, left: -12, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="category" stroke="#94a3b8" fontSize={11} />
                    <YAxis domain={[0, 100]} stroke="#94a3b8" fontSize={11} />
                    <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 8, fontSize: 12 }} />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    <Bar dataKey="Recall@5 (%)" fill="#34d399" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="MRR (%)" fill="#22d3ee" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* Detailed Cases Table */}
            <div className="rounded-2xl border overflow-hidden" style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}>
              <div className="px-5 py-3 border-b flex items-center justify-between" style={{ borderColor: 'var(--border)' }}>
                <h3 className="text-sm font-semibold text-white">Inspectable Evaluation Cases ({evals.total_cases})</h3>
                <span className="mono text-[11px] text-slate-400">Run: {new Date(evals.run_at).toLocaleString()}</span>
              </div>
              <div className="overflow-x-auto max-h-96 overflow-y-auto">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-900 text-slate-400 border-b border-slate-800">
                    <tr>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5">Category</th>
                      <th className="px-4 py-2.5">Query</th>
                      <th className="px-4 py-2.5">Rank</th>
                      <th className="px-4 py-2.5">Latency</th>
                      <th className="px-4 py-2.5">Top Result</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {evals.cases.map((c) => (
                      <tr key={c.id} className="hover:bg-slate-800/30">
                        <td className="px-4 py-2">
                          {c.hit_at_5 ? (
                            <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                          ) : (
                            <XCircle className="w-4 h-4 text-rose-400" />
                          )}
                        </td>
                        <td className="px-4 py-2 whitespace-nowrap text-slate-300">{c.category}</td>
                        <td className="px-4 py-2 text-slate-100 max-w-xs truncate">{c.query}</td>
                        <td className="px-4 py-2 mono text-cyan-300">{c.first_relevant_rank ?? '—'}</td>
                        <td className="px-4 py-2 mono text-slate-400">{c.latency_ms}ms</td>
                        <td className="px-4 py-2 text-slate-400 max-w-xs truncate">{c.top_result}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
