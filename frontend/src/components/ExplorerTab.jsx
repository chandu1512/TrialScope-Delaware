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
import { ExternalLink, ShieldAlert } from 'lucide-react'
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
    if (name === 'Kent') return active ? '#b3741c' : '#d6a55c'
    if (name === 'Sussex') return active ? '#0d5c63' : '#538e93'
    return active ? '#1f6f4a' : '#6aa387'
  }

  return (
    <svg viewBox="0 0 220 340" className="w-full max-w-[185px] mx-auto select-none">
      <g onClick={() => onSelect('New Castle')} className="cursor-pointer transition-opacity hover:opacity-90">
        <path
          d="M54,22 L106,16 L128,40 L132,72 L138,108 L122,126 L76,128 L64,90 L52,52 Z"
          fill={fillFor('New Castle')}
          stroke="#f8f7f4"
          strokeWidth={selectedCounty === 'New Castle' ? 3 : 2}
        />
        <text x="95" y="75" textAnchor="middle" fill="#fff" fontSize="10.5" fontWeight="600">New Castle</text>
        <text x="95" y="90" textAnchor="middle" fill="#f1f5f9" fontSize="10" fontFamily="IBM Plex Mono">
          {byName['New Castle']?.recruiting_trials ?? '—'} open
        </text>
      </g>
      <g onClick={() => onSelect('Kent')} className="cursor-pointer transition-opacity hover:opacity-90">
        <path
          d="M76,128 L122,126 L138,108 L152,148 L156,192 L138,214 L82,216 L76,168 Z"
          fill={fillFor('Kent')}
          stroke="#f8f7f4"
          strokeWidth={selectedCounty === 'Kent' ? 3 : 2}
        />
        <text x="114" y="164" textAnchor="middle" fill="#fff" fontSize="11" fontWeight="600">Kent</text>
        <text x="114" y="180" textAnchor="middle" fill="#fff" fontSize="10" fontFamily="IBM Plex Mono">
          {byName['Kent']?.recruiting_trials ?? '—'} open
        </text>
      </g>
      <g onClick={() => onSelect('Sussex')} className="cursor-pointer transition-opacity hover:opacity-90">
        <path
          d="M82,216 L138,214 L156,192 L176,222 L188,266 L192,312 L88,314 L84,264 Z"
          fill={fillFor('Sussex')}
          stroke="#f8f7f4"
          strokeWidth={selectedCounty === 'Sussex' ? 3 : 2}
        />
        <text x="135" y="264" textAnchor="middle" fill="#fff" fontSize="11" fontWeight="600">Sussex</text>
        <text x="135" y="280" textAnchor="middle" fill="#f1f5f9" fontSize="10" fontFamily="IBM Plex Mono">
          {byName['Sussex']?.recruiting_trials ?? '—'} open
        </text>
      </g>
    </svg>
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

  const countyChartData = useMemo(
    () =>
      (epi?.counties || []).map((c) => ({
        name: c.name,
        Incidence: c.incidence_rate,
        Mortality: c.mortality_rate,
        'Open trials': c.recruiting_trials,
      })),
    [epi]
  )

  const disparityData = useMemo(() => {
    if (!epi?.records) return []
    const areas = ['Delaware', 'United States', 'New Castle', 'Kent', 'Sussex']
    return areas.map((area) => {
      const row = { area: area === 'United States' ? 'US Avg' : area }
      for (const race of ['White (Non-Hispanic)', 'Black (Non-Hispanic)', 'Hispanic (Any Race)']) {
        const hit = epi.records.find(
          (r) =>
            r.metric === 'incidence' &&
            r.cancer_site === selectedSite &&
            r.area === area &&
            r.race === race
        )
        const short = race.startsWith('White') ? 'White' : race.startsWith('Black') ? 'Black' : 'Hispanic'
        row[short] = hit?.rate_per_100k ?? null
      }
      return row
    })
  }, [epi, selectedSite])

  const faersChartData = useMemo(
    () =>
      (drugDetail?.faers_top_reactions || []).slice(0, 8).map((r) => ({
        term: r.term.length > 28 ? r.term.slice(0, 27) + '…' : r.term,
        reports: r.count,
      })),
    [drugDetail]
  )

  return (
    <div className="h-full overflow-y-auto px-4 sm:px-7 py-6">
      <div className="max-w-7xl mx-auto space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-editorial text-2xl sm:text-3xl font-semibold text-[#182026] tracking-tight">
              Delaware cancer burden & drug safety
            </h1>
            <p className="text-[13.5px] text-[#5a6672] mt-1">
              County-level incidence (2019–2023) and mortality (2020–2024) from NCI/CDC, paired with openFDA safety reports.
            </p>
          </div>
          {epi?.source_url && (
            <a
              href={epi.source_url}
              target="_blank"
              rel="noreferrer"
              className="text-[12px] text-[#0d5c63] hover:underline inline-flex items-center gap-1"
            >
              NCI/CDC State Cancer Profiles <ExternalLink className="w-3 h-3" />
            </a>
          )}
        </div>

        {/* Row 1: County Map + Chart */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-5 surface-card rounded-lg p-5 flex flex-col sm:flex-row gap-5 items-center">
            <DelawareMap counties={epi?.counties} selectedCounty={selectedCounty} onSelect={setSelectedCounty} />
            <div className="flex-1 space-y-3 w-full">
              <div>
                <div className="text-[11px] uppercase tracking-wider text-[#66727f]">Selected county</div>
                <h2 className="font-editorial text-2xl font-semibold text-[#182026]">{selectedCounty}</h2>
                <p className="text-[12px] text-[#5a6672]">{countyInfo?.hub}</p>
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                <div className="rounded p-2.5 border" style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}>
                  <div className="text-[10.5px] text-[#66727f]">Incidence / 100k</div>
                  <div className="mono text-lg font-semibold text-[#8c5a13]">{countyInfo?.incidence_rate ?? '—'}</div>
                </div>
                <div className="rounded p-2.5 border" style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}>
                  <div className="text-[10.5px] text-[#66727f]">Mortality / 100k</div>
                  <div className="mono text-lg font-semibold text-[#9c2f2f]">{countyInfo?.mortality_rate ?? '—'}</div>
                </div>
                <div className="rounded p-2.5 border" style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}>
                  <div className="text-[10.5px] text-[#66727f]">Open trials</div>
                  <div className="mono text-lg font-semibold text-[#1f6f4a]">{countyInfo?.recruiting_trials ?? '—'}</div>
                </div>
                <div className="rounded p-2.5 border" style={{ background: 'var(--bg-page)', borderColor: 'var(--border)' }}>
                  <div className="text-[10.5px] text-[#66727f]">Trials / 1k cases</div>
                  <div className="mono text-lg font-semibold text-[#0d5c63]">{countyInfo?.trials_per_1000_cases ?? '—'}</div>
                </div>
              </div>
              <p className="text-[12px] text-[#43505c] leading-relaxed">{countyInfo?.highlight}</p>
            </div>
          </div>

          <div className="lg:col-span-7 surface-card rounded-lg p-5">
            <h3 className="text-[14px] font-semibold text-[#182026] mb-1">
              County cancer rates vs. open recruiting trials
            </h3>
            <p className="text-[11.5px] text-[#66727f] mb-3">
              Shown on separate scales so rates per 100,000 and trial counts are never mixed on the same axis.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <div className="text-[11px] font-medium text-[#5a6672] mb-1.5">
                  Age-adjusted rate (per 100,000)
                </div>
                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={countyChartData} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e9e6de" />
                      <XAxis dataKey="name" stroke="#5a6672" fontSize={11} />
                      <YAxis stroke="#5a6672" fontSize={10.5} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                      <Bar dataKey="Incidence" fill="#c78a32" radius={[3, 3, 0, 0]} />
                      <Bar dataKey="Mortality" fill="#b44a4a" radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
              <div>
                <div className="text-[11px] font-medium text-[#5a6672] mb-1.5">
                  Open recruiting trials (count)
                </div>
                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={countyChartData} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e9e6de" />
                      <XAxis dataKey="name" stroke="#5a6672" fontSize={11} />
                      <YAxis allowDecimals={false} stroke="#5a6672" fontSize={10.5} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                      <Bar dataKey="Open trials" fill="#1f6f4a" radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Row 2: Racial/Ethnic Disparity */}
        <div className="surface-card rounded-lg p-5">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <div>
              <h3 className="text-[14px] font-semibold text-[#182026]">
                Age-adjusted incidence rates by race and ethnicity (per 100,000)
              </h3>
              <p className="text-[12px] text-[#66727f] mt-0.5">
                Blank bars indicate counts suppressed by NCI/CDC for small-sample privacy.
              </p>
            </div>
            <select
              value={selectedSite}
              onChange={(e) => setSelectedSite(e.target.value)}
              className="text-[12.5px] px-3 py-1.5 rounded border bg-[#f8f7f4] text-[#182026] outline-none"
              style={{ borderColor: 'var(--border-strong)' }}
            >
              {SITES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </div>
          <div className="h-68 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={disparityData} margin={{ top: 8, right: 16, left: -8, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e9e6de" />
                <XAxis dataKey="area" stroke="#5a6672" fontSize={12} />
                <YAxis stroke="#5a6672" fontSize={11} />
                <Tooltip contentStyle={TOOLTIP_STYLE} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="White" fill="#0d5c63" radius={[3, 3, 0, 0]} />
                <Bar dataKey="Black" fill="#526096" radius={[3, 3, 0, 0]} />
                <Bar dataKey="Hispanic" fill="#4f9473" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Row 3: Hospitals + openFDA */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-5 surface-card rounded-lg p-5">
            <h3 className="text-[14px] font-semibold text-[#182026] mb-3">
              Major Delaware trial sites
            </h3>
            <div className="divide-y max-h-96 overflow-y-auto pr-1" style={{ borderColor: 'var(--border)' }}>
              {(stats?.top_de_facilities || []).map((f, i) => (
                <div key={i} className="py-2.5 flex items-center justify-between gap-2 text-[12.5px]">
                  <div className="min-w-0">
                    <div className="font-medium text-[#182026] truncate">{f.facility}</div>
                    <div className="text-[11px] text-[#66727f]">{f.city} · {f.county || 'DE'} County</div>
                  </div>
                  <div className="text-right shrink-0 mono">
                    <div className="text-[#1f6f4a] font-medium text-[12px]">{f.recruiting} open</div>
                    <div className="text-[10.5px] text-[#66727f]">{f.trials} total</div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="lg:col-span-7 surface-card rounded-lg p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[14px] font-semibold text-[#182026]">
                FDA drug safety reports (FAERS)
              </h3>
              <select
                value={selectedDrugName}
                onChange={(e) => setSelectedDrugName(e.target.value)}
                className="text-[12.5px] px-2.5 py-1.5 rounded border bg-[#f8f7f4] text-[#182026] outline-none"
                style={{ borderColor: 'var(--border-strong)' }}
              >
                {drugs.map((d) => (
                  <option key={d.generic_name} value={d.generic_name}>
                    {d.brand_name} ({d.generic_name})
                  </option>
                ))}
              </select>
            </div>
            <p className="text-[11.5px] text-[#66727f] -mt-2 leading-snug">
              FAERS reports reflect submitted adverse events — they do <strong className="font-medium text-[#43505c]">not</strong> prove causation, verify diagnosis, or measure true incidence rates.
            </p>

            {drugDetail && (
              <>
                <div className="flex flex-wrap items-center gap-2 text-[12px]">
                  <span className="px-2 py-0.5 rounded bg-[#f1efe9] text-[#43505c] border border-[#e3e0d8]">
                    {drugDetail.drug_class}
                  </span>
                  <span className="mono text-[#43505c]">
                    {drugDetail.faers_total_reports?.toLocaleString()} reports
                  </span>
                  <a
                    href={drugDetail.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="ml-auto text-[#0d5c63] hover:underline inline-flex items-center gap-1"
                  >
                    DailyMed label <ExternalLink className="w-3 h-3" />
                  </a>
                </div>

                {drugDetail.sections?.boxed_warning && (
                  <div className="rounded-md p-3 border text-[12px] flex gap-2" style={{ background: 'var(--brick-soft)', borderColor: 'var(--brick-border)', color: '#7a2323' }}>
                    <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5 text-[#9c2f2f]" />
                    <div className="line-clamp-3">
                      <strong className="font-semibold">FDA boxed warning: </strong>
                      {drugDetail.sections.boxed_warning}
                    </div>
                  </div>
                )}

                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={faersChartData} layout="vertical" margin={{ top: 4, right: 24, left: 4, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e9e6de" />
                      <XAxis type="number" stroke="#5a6672" fontSize={10} />
                      <YAxis type="category" dataKey="term" width={165} stroke="#43505c" fontSize={10.5} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} />
                      <Bar dataKey="reports" fill="#b3741c" radius={[0, 3, 3, 0]} />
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
