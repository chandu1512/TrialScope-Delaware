import { useEffect, useMemo, useState } from 'react'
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
import { Building2, ShieldAlert, Pill, ExternalLink, Activity } from 'lucide-react'
import { api } from '../api'

const SITES = [
  'All Cancer Sites',
  'Breast (Female)',
  'Lung & Bronchus',
  'Colon & Rectum',
  'Prostate',
]

function DelawareMap({ counties, selectedCounty, onSelect }) {
  const byName = Object.fromEntries((counties || []).map((c) => [c.name, c]))
  const fillFor = (name) => {
    const active = selectedCounty === name
    if (name === 'Kent') return active ? '#f59e0b' : '#b45309'
    if (name === 'Sussex') return active ? '#22d3ee' : '#0e7490'
    return active ? '#34d399' : '#047857'
  }

  return (
    <svg viewBox="0 0 220 340" className="w-full max-w-[200px] mx-auto select-none">
      {/* New Castle County */}
      <g onClick={() => onSelect('New Castle')} className="cursor-pointer transition-opacity hover:opacity-95">
        <path
          d="M68,20 L102,16 L124,38 L128,68 L138,108 L122,126 L76,128 L66,88 L56,50 Z"
          fill={fillFor('New Castle')}
          stroke={selectedCounty === 'New Castle' ? '#f8fafc' : '#0c1424'}
          strokeWidth={selectedCounty === 'New Castle' ? 2.5 : 2}
        />
        <text x="95" y="70" textAnchor="middle" fill="#fff" fontSize="11" fontWeight="700">New Castle</text>
        <text x="95" y="86" textAnchor="middle" fill="#e2e8f0" fontSize="10" fontFamily="JetBrains Mono">
          {byName['New Castle']?.recruiting_trials ?? '—'} open
        </text>
      </g>
      {/* Kent County */}
      <g onClick={() => onSelect('Kent')} className="cursor-pointer transition-opacity hover:opacity-95">
        <path
          d="M76,128 L122,126 L138,108 L152,148 L156,192 L138,214 L82,216 L76,168 Z"
          fill={fillFor('Kent')}
          stroke={selectedCounty === 'Kent' ? '#f8fafc' : '#0c1424'}
          strokeWidth={selectedCounty === 'Kent' ? 2.5 : 2}
        />
        <text x="114" y="164" textAnchor="middle" fill="#fff" fontSize="11" fontWeight="700">Kent</text>
        <text x="114" y="180" textAnchor="middle" fill="#fef3c7" fontSize="10" fontFamily="JetBrains Mono">
          {byName['Kent']?.recruiting_trials ?? '—'} open
        </text>
      </g>
      {/* Sussex County */}
      <g onClick={() => onSelect('Sussex')} className="cursor-pointer transition-opacity hover:opacity-95">
        <path
          d="M82,216 L138,214 L156,192 L176,222 L188,266 L192,312 L88,314 L84,264 Z"
          fill={fillFor('Sussex')}
          stroke={selectedCounty === 'Sussex' ? '#f8fafc' : '#0c1424'}
          strokeWidth={selectedCounty === 'Sussex' ? 2.5 : 2}
        />
        <text x="135" y="264" textAnchor="middle" fill="#fff" fontSize="11" fontWeight="700">Sussex</text>
        <text x="135" y="280" textAnchor="middle" fill="#cffafe" fontSize="10" fontFamily="JetBrains Mono">
          {byName['Sussex']?.recruiting_trials ?? '—'} open
        </text>
      </g>
    </svg>
  )
}

export default function ExplorerTab({ stats }) {
  const [epi, setEpi] = useState(null)
  const [drugs, setDrugs] = useState([])
  const [selectedCounty, setSelectedCounty] = useState('Kent')
  const [selectedSite, setSelectedSite] = useState('All Cancer Sites')
  const [selectedDrugName, setSelectedDrugName] = useState('pembrolizumab')
  const [drugDetail, setDrugDetail] = useState(null)

  useEffect(() => {
    api.epidemiology().then(setEpi).catch(() => {})
    api.drugs().then((d) => setDrugs(d.items || [])).catch(() => {})
  }, [])

  useEffect(() => {
    if (!selectedDrugName) return
    api.drugDetail(selectedDrugName).then(setDrugDetail).catch(() => {})
  }, [selectedDrugName])

  const countyInfo = useMemo(
    () => epi?.counties?.find((c) => c.name === selectedCounty),
    [epi, selectedCounty]
  )

  const countyChartData = useMemo(() => {
    if (!epi?.counties) return []
    return epi.counties.map((c) => ({
      name: c.name,
      Incidence: c.incidence_rate,
      Mortality: c.mortality_rate,
      'Open Trials': c.recruiting_trials,
    }))
  }, [epi])

  const disparityData = useMemo(() => {
    if (!epi?.records) return []
    const areas = ['Delaware', 'United States', 'New Castle', 'Kent', 'Sussex']
    return areas.map((area) => {
      const row = { area: area === 'United States' ? 'US Avg' : area }
      for (const race of ['All Races', 'White (Non-Hispanic)', 'Black (Non-Hispanic)', 'Hispanic (Any Race)']) {
        const hit = epi.records.find(
          (r) =>
            r.metric === 'incidence' &&
            r.cancer_site === selectedSite &&
            r.area === area &&
            r.race === race
        )
        const short = race.startsWith('White') ? 'White' : race.startsWith('Black') ? 'Black' : race.startsWith('Hispanic') ? 'Hispanic' : 'All'
        row[short] = hit?.rate_per_100k ?? null
      }
      return row
    })
  }, [epi, selectedSite])

  const faersChartData = useMemo(() => {
    return (drugDetail?.faers_top_reactions || []).slice(0, 8).map((r) => ({
      term: r.term.length > 22 ? r.term.slice(0, 22) + '…' : r.term,
      reports: r.count,
    }))
  }, [drugDetail])

  return (
    <div className="h-full overflow-y-auto px-4 sm:px-6 py-6">
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-xl font-bold text-white tracking-tight">
              Delaware Cancer Intelligence & openFDA Safety
            </h2>
            <p className="text-xs text-slate-400 mt-1">
              Official NCI/CDC State Cancer Profiles (2019–2023 incidence, 2020–2024 mortality) paired with live openFDA oncology drug safety profiles.
            </p>
          </div>
          {epi?.source_url && (
            <a
              href={epi.source_url} target="_blank" rel="noreferrer"
              className="text-xs text-cyan-300 hover:text-cyan-200 inline-flex items-center gap-1"
            >
              Source: NCI/CDC State Cancer Profiles <ExternalLink className="w-3 h-3" />
            </a>
          )}
        </div>

        {/* Row 1: Delaware County Map + Burden vs Access Chart */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div
            className="lg:col-span-5 rounded-2xl p-5 border flex flex-col sm:flex-row gap-5 items-center"
            style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}
          >
            <DelawareMap
              counties={epi?.counties}
              selectedCounty={selectedCounty}
              onSelect={setSelectedCounty}
            />
            <div className="flex-1 space-y-3 w-full">
              <div>
                <span className="mono text-[10px] uppercase tracking-wider text-cyan-400">Selected County</span>
                <h3 className="text-lg font-bold text-white">{selectedCounty} County</h3>
                <p className="text-xs text-slate-400">{countyInfo?.hub}</p>
              </div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="rounded-lg p-2.5 bg-slate-900/70 border border-slate-800">
                  <div className="text-slate-400 text-[10px]">Incidence / 100k</div>
                  <div className="mono text-base font-bold text-amber-300">{countyInfo?.incidence_rate ?? '—'}</div>
                </div>
                <div className="rounded-lg p-2.5 bg-slate-900/70 border border-slate-800">
                  <div className="text-slate-400 text-[10px]">Mortality / 100k</div>
                  <div className="mono text-base font-bold text-rose-300">{countyInfo?.mortality_rate ?? '—'}</div>
                </div>
                <div className="rounded-lg p-2.5 bg-slate-900/70 border border-slate-800">
                  <div className="text-slate-400 text-[10px]">Open DE Trials</div>
                  <div className="mono text-base font-bold text-emerald-300">{countyInfo?.recruiting_trials ?? '—'}</div>
                </div>
                <div className="rounded-lg p-2.5 bg-slate-900/70 border border-slate-800">
                  <div className="text-slate-400 text-[10px]">Trials / 1k Cases</div>
                  <div className="mono text-base font-bold text-cyan-300">{countyInfo?.trials_per_1000_cases ?? '—'}</div>
                </div>
              </div>
              <p className="text-[11px] text-slate-300 leading-relaxed">{countyInfo?.highlight}</p>
            </div>
          </div>

          <div
            className="lg:col-span-7 rounded-2xl p-5 border"
            style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}
          >
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <Activity className="w-4 h-4 text-cyan-400" />
                County Cancer Burden vs. Open Recruiting Trials
              </h3>
            </div>
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={countyChartData} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="name" stroke="#94a3b8" fontSize={12} />
                  <YAxis stroke="#94a3b8" fontSize={11} />
                  <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 8, fontSize: 12 }} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="Incidence" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="Mortality" fill="#fb7185" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="Open Trials" fill="#34d399" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>

        {/* Row 2: Racial/Ethnic Disparity Chart */}
        <div
          className="rounded-2xl p-5 border"
          style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}
        >
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <div>
              <h3 className="text-sm font-semibold text-white">
                Incidence Rate Disparities by Race/Ethnicity (per 100,000, Age-Adjusted)
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">Compare Delaware counties against US averages across demographic groups.</p>
            </div>
            <select
              value={selectedSite}
              onChange={(e) => setSelectedSite(e.target.value)}
              className="text-xs px-3 py-1.5 rounded-lg border border-slate-700 bg-slate-900 text-slate-100 outline-none"
            >
              {SITES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </div>
          <div className="h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={disparityData} margin={{ top: 8, right: 16, left: -8, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="area" stroke="#94a3b8" fontSize={12} />
                <YAxis stroke="#94a3b8" fontSize={11} />
                <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 8, fontSize: 12 }} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="White" fill="#38bdf8" radius={[4, 4, 0, 0]} />
                <Bar dataKey="Black" fill="#a78bfa" radius={[4, 4, 0, 0]} />
                <Bar dataKey="Hispanic" fill="#34d399" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Row 3: Top DE Hospitals + openFDA Safety Explorer */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Hospitals */}
          <div
            className="lg:col-span-5 rounded-2xl p-5 border"
            style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}
          >
            <h3 className="text-sm font-semibold text-white flex items-center gap-2 mb-3">
              <Building2 className="w-4 h-4 text-emerald-400" />
              Top Delaware Trial Sites
            </h3>
            <div className="space-y-2 max-h-96 overflow-y-auto pr-1">
              {(stats?.top_de_facilities || []).map((f, i) => (
                <div key={i} className="rounded-lg p-2.5 bg-slate-900/65 border border-slate-800/80 flex items-center justify-between gap-2 text-xs">
                  <div className="min-w-0">
                    <div className="font-medium text-slate-100 truncate">{f.facility}</div>
                    <div className="text-[11px] text-slate-400">{f.city} · {f.county || 'DE'} County</div>
                  </div>
                  <div className="text-right shrink-0 mono">
                    <div className="text-emerald-300 font-semibold">{f.recruiting} open</div>
                    <div className="text-[10px] text-slate-500">{f.trials} total</div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* openFDA Drug Safety */}
          <div
            className="lg:col-span-7 rounded-2xl p-5 border space-y-4"
            style={{ background: 'var(--bg-card)', borderColor: 'var(--border)' }}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <Pill className="w-4 h-4 text-amber-400" />
                openFDA Oncology Drug Safety & FAERS Reports
              </h3>
              <select
                value={selectedDrugName}
                onChange={(e) => setSelectedDrugName(e.target.value)}
                className="text-xs px-2.5 py-1.5 rounded-lg border border-slate-700 bg-slate-900 text-slate-100 outline-none"
              >
                {drugs.map((d) => (
                  <option key={d.generic_name} value={d.generic_name}>
                    {d.brand_name} ({d.generic_name})
                  </option>
                ))}
              </select>
            </div>

            {drugDetail && (
              <>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30">
                    {drugDetail.drug_class}
                  </span>
                  <span className="mono text-slate-300">
                    {drugDetail.faers_total_reports?.toLocaleString()} FAERS reports
                  </span>
                  <a
                    href={drugDetail.source_url} target="_blank" rel="noreferrer"
                    className="ml-auto text-cyan-300 hover:underline inline-flex items-center gap-1"
                  >
                    DailyMed Label <ExternalLink className="w-3 h-3" />
                  </a>
                </div>

                {drugDetail.sections?.boxed_warning && (
                  <div className="rounded-lg p-3 border border-rose-500/35 bg-rose-500/10 text-xs text-rose-200 flex gap-2">
                    <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5 text-rose-400" />
                    <div className="line-clamp-3">
                      <strong className="text-rose-300">FDA Boxed Warning: </strong>
                      {drugDetail.sections.boxed_warning}
                    </div>
                  </div>
                )}

                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={faersChartData} layout="vertical" margin={{ top: 4, right: 20, left: 10, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis type="number" stroke="#94a3b8" fontSize={10} />
                      <YAxis type="category" dataKey="term" width={130} stroke="#cbd5e1" fontSize={10} />
                      <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 8, fontSize: 12 }} />
                      <Bar dataKey="reports" fill="#fbbf24" radius={[0, 4, 4, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
