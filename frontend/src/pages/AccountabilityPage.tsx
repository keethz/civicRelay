import { useEffect, useState } from 'react';
import axios from 'axios';

// ── Types ──────────────────────────────────────────────────────────────────────
interface AgencyStat {
  agency: string;
  total_reports: number;
  resolved: number;
  overdue: number;
  disputed: number;
  avg_response_hours: number | null;
  avg_resolution_hours: number | null;
  resolution_rate: number;
  dispute_rate: number;
  sla_met_rate: number | null;
  sla_target_hours: number;
}
interface CategoryItem { category: string; count: number; }
interface TrendItem { week: string; submitted: number; resolved: number; }
interface OverdueReport {
  id: number; description: string; category: string; agency: string;
  urgency: string; age_hours: number; sla_hours: number;
  latitude: number; longitude: number; created_at: string;
}
interface Hotspot { lat: number; lng: number; count: number; categories: Record<string, number>; }
interface Overall {
  total: number; resolved: number; in_progress: number; pending: number;
  disputed: number; overdue: number;
  resolution_rate: number; dispute_rate: number; overdue_rate: number;
}
interface AccountabilityData {
  generated_at: string;
  overall: Overall;
  agency_stats: AgencyStat[];
  category_breakdown: CategoryItem[];
  trend_weekly: TrendItem[];
  overdue_reports: OverdueReport[];
  neighbourhood_hotspots: Hotspot[];
  sla_targets: Record<string, number>;
}

// ── Labels ─────────────────────────────────────────────────────────────────────
const AGENCY_LABELS: Record<string, string> = {
  waste_disposal: 'Waste Disposal', public_works: 'Public Works',
  electric_utility: 'Electric Utility', police: 'Police (Non-Emergency)',
  dispatcher: 'Human Dispatcher',
};
const CAT_LABELS: Record<string, string> = {
  waste: 'Waste', roads: 'Roads', power: 'Power', safety: 'Safety', unsure: 'Unsure',
};
const AGENCY_COLORS: Record<string, string> = {
  waste_disposal: '#22c55e', public_works: '#3b82f6', electric_utility: '#f59e0b',
  police: '#ef4444', dispatcher: '#8b5cf6',
};
const CAT_COLORS: Record<string, string> = {
  waste: '#22c55e', roads: '#3b82f6', power: '#f59e0b', safety: '#ef4444', unsure: '#8b5cf6',
};

function fmtHours(h: number | null) {
  if (h === null || h === undefined) return '—';
  if (h < 24) return `${h.toFixed(1)}h`;
  return `${(h / 24).toFixed(1)}d`;
}
function pct(r: number) { return `${Math.round(r * 100)}%`; }

// ── Reusable SVG components ────────────────────────────────────────────────────

/** Horizontal bar chart */
function BarChart({ data, valueKey, labelKey, colorFn, maxW = 300 }:
  { data: any[]; valueKey: string; labelKey: string; colorFn: (d: any) => string; maxW?: number }) {
  if (!data.length) return <p className="muted">No data.</p>;
  const max = Math.max(...data.map(d => d[valueKey]), 1);
  return (
    <svg width="100%" viewBox={`0 0 ${maxW + 100} ${data.length * 28}`} style={{ display: 'block' }}>
      {data.map((d, i) => {
        const bw = Math.max(2, (d[valueKey] / max) * maxW);
        const y = i * 28;
        return (
          <g key={i}>
            <text x={0} y={y + 16} fontSize={11} fill="#57606a">{d[labelKey]}</text>
            <rect x={0} y={y + 20} width={bw} height={10} rx={3} fill={colorFn(d)} opacity={0.85} />
            <text x={bw + 5} y={y + 29} fontSize={10} fill="#1f2328">{d[valueKey]}</text>
          </g>
        );
      })}
    </svg>
  );
}

/** Grouped line/area chart for weekly trend */
function TrendChart({ data }: { data: TrendItem[] }) {
  if (!data.length) return <p className="muted">No trend data yet.</p>;
  const W = 480; const H = 140; const PAD = { l: 32, r: 10, t: 10, b: 28 };
  const iW = W - PAD.l - PAD.r;
  const iH = H - PAD.t - PAD.b;
  const maxV = Math.max(...data.flatMap(d => [d.submitted, d.resolved]), 1);
  const xOf = (i: number) => PAD.l + (i / Math.max(data.length - 1, 1)) * iW;
  const yOf = (v: number) => PAD.t + iH - (v / maxV) * iH;
  const pts = (key: 'submitted' | 'resolved') =>
    data.map((d, i) => `${xOf(i)},${yOf(d[key])}`).join(' ');
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', display: 'block' }}>
      {/* Y gridlines */}
      {[0, 0.25, 0.5, 0.75, 1].map(f => (
        <line key={f} x1={PAD.l} x2={W - PAD.r} y1={PAD.t + iH * (1 - f)} y2={PAD.t + iH * (1 - f)}
          stroke="#e5e7eb" strokeWidth={1} />
      ))}
      {/* Area fill — submitted */}
      <polyline points={pts('submitted')} fill="none" stroke="#3b82d4" strokeWidth={2} />
      <polyline points={pts('resolved')} fill="none" stroke="#22c55e" strokeWidth={2} strokeDasharray="4 2" />
      {/* X labels */}
      {data.map((d, i) => (
        i % Math.max(1, Math.floor(data.length / 6)) === 0
          ? <text key={i} x={xOf(i)} y={H - 6} fontSize={9} fill="#57606a" textAnchor="middle">{d.week.slice(5)}</text>
          : null
      ))}
      {/* Legend */}
      <rect x={PAD.l} y={PAD.t} width={10} height={3} fill="#3b82d4" />
      <text x={PAD.l + 13} y={PAD.t + 7} fontSize={9} fill="#3b82d4">Submitted</text>
      <rect x={PAD.l + 70} y={PAD.t} width={10} height={3} fill="#22c55e" />
      <text x={PAD.l + 83} y={PAD.t + 7} fontSize={9} fill="#22c55e">Resolved</text>
    </svg>
  );
}

/** Donut chart */
function Donut({ value, total, color, label }:
  { value: number; total: number; color: string; label: string }) {
  const r = 36; const cx = 44; const cy = 44;
  const circ = 2 * Math.PI * r;
  const frac = total > 0 ? value / total : 0;
  const dash = frac * circ;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4, minWidth: 90 }}>
      <svg viewBox="0 0 88 88" style={{ width: 88 }}>
        <circle cx={cx} cy={cy} r={r} fill="none" stroke="#e5e7eb" strokeWidth={10} />
        <circle cx={cx} cy={cy} r={r} fill="none" stroke={color} strokeWidth={10}
          strokeDasharray={`${dash} ${circ}`} strokeLinecap="round"
          transform={`rotate(-90 ${cx} ${cy})`} />
        <text x={cx} y={cy + 5} textAnchor="middle" fontSize={13} fontWeight={700} fill="#1f2328">
          {Math.round(frac * 100)}%
        </text>
      </svg>
      <span style={{ fontSize: 11, color: '#57606a', textAlign: 'center' }}>{label}</span>
    </div>
  );
}

/** Simple heatmap grid using SVG */
function HeatmapGrid({ hotspots }: { hotspots: Hotspot[] }) {
  if (!hotspots.length) return <p className="muted">No hotspot data yet.</p>;
  const W = 460; const H = 220;
  const lats = hotspots.map(h => h.lat); const lngs = hotspots.map(h => h.lng);
  const minLat = Math.min(...lats); const maxLat = Math.max(...lats);
  const minLng = Math.min(...lngs); const maxLng = Math.max(...lngs);
  const latR = maxLat - minLat || 0.01; const lngR = maxLng - minLng || 0.01;
  const maxCnt = Math.max(...hotspots.map(h => h.count), 1);
  const pad = 20;
  const iW = W - pad * 2; const iH = H - pad * 2;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', display: 'block' }}>
      <rect x={pad} y={pad} width={iW} height={iH} fill="#f7f8fa" rx={4} />
      {hotspots.map((h, i) => {
        const x = pad + ((h.lng - minLng) / lngR) * iW;
        const y = pad + ((maxLat - h.lat) / latR) * iH;
        const r = Math.max(5, (h.count / maxCnt) * 20);
        const alpha = 0.3 + (h.count / maxCnt) * 0.65;
        const topCat = Object.entries(h.categories).sort((a, b) => b[1] - a[1])[0]?.[0] ?? 'unsure';
        const fill = CAT_COLORS[topCat] ?? '#3b82d4';
        return (
          <circle key={i} cx={x} cy={y} r={r}
            fill={fill} fillOpacity={alpha} stroke={fill} strokeWidth={1} strokeOpacity={0.5}>
            <title>{`${h.count} open issue${h.count > 1 ? 's' : ''}\n${Object.entries(h.categories).map(([k, v]) => `${k}: ${v}`).join(', ')}`}</title>
          </circle>
        );
      })}
      <text x={pad + 4} y={H - 6} fontSize={9} fill="#57606a">Bubble size ∝ open issues · colour = dominant category</text>
    </svg>
  );
}

/** SLA gauge bar */
function SlaBar({ met, target }: { met: number | null; target: number }) {
  const pctVal = met !== null ? met : 0;
  const color = pctVal >= 0.8 ? '#22c55e' : pctVal >= 0.5 ? '#f59e0b' : '#ef4444';
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
      <div style={{ flex: 1, background: '#e5e7eb', borderRadius: 4, height: 8, overflow: 'hidden' }}>
        <div style={{ width: `${Math.round(pctVal * 100)}%`, background: color, height: '100%', transition: 'width 0.5s' }} />
      </div>
      <span style={{ fontSize: 12, minWidth: 36, textAlign: 'right', color }}>
        {met !== null ? pct(met) : '—'}
      </span>
      <span style={{ fontSize: 11, color: '#57606a' }}>/ SLA {target}h</span>
    </div>
  );
}

// ── Main page ──────────────────────────────────────────────────────────────────
export default function AccountabilityPage() {
  const [data, setData] = useState<AccountabilityData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [tab, setTab] = useState<'overview' | 'agencies' | 'trends' | 'overdue' | 'heatmap'>('overview');

  const load = () => {
    setLoading(true);
    axios.get('/accountability')
      .then(r => setData(r.data))
      .catch(e => setError(e?.response?.data?.detail ?? 'Could not load accountability data.'))
      .finally(() => setLoading(false));
  };
  useEffect(load, []);

  if (loading) return <div style={{ padding: '2rem', textAlign: 'center' }}><span className="spinner" /> Loading dashboard…</div>;
  if (error) return <div className="error-msg" style={{ margin: '2rem' }}>{error}</div>;
  if (!data) return null;

  const { overall, agency_stats, category_breakdown, trend_weekly, overdue_reports, neighbourhood_hotspots } = data;

  return (
    <div>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1.25rem', flexWrap: 'wrap', gap: '0.75rem' }}>
        <div>
          <h2 style={{ margin: 0 }}>Public Accountability Dashboard</h2>
          <p className="muted" style={{ margin: '4px 0 0' }}>
            Are civic issues being addressed? Updated as reports are filed and resolved. ·{' '}
            <span style={{ fontSize: '0.8rem' }}>Generated {new Date(data.generated_at).toLocaleString()}</span>
          </p>
        </div>
        <button className="btn btn-secondary btn-sm" onClick={load}>↻ Refresh</button>
      </div>

      {/* Top KPI strip */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: '0.75rem', marginBottom: '1.5rem' }}>
        {[
          { label: 'Total Reports', value: overall.total, color: '#1f2328' },
          { label: 'Resolved', value: overall.resolved, color: '#22c55e' },
          { label: 'In Progress', value: overall.in_progress, color: '#3b82d4' },
          { label: 'Overdue', value: overall.overdue, color: '#ef4444' },
          { label: 'Pending', value: overall.pending, color: '#f59e0b' },
          { label: 'Disputed', value: overall.disputed, color: '#8b5cf6' },
        ].map(k => (
          <div key={k.label} className="card" style={{ textAlign: 'center', padding: '0.9rem 0.5rem' }}>
            <div style={{ fontSize: '1.9rem', fontWeight: 800, color: k.color, lineHeight: 1 }}>{k.value}</div>
            <div style={{ fontSize: '0.78rem', color: '#57606a', marginTop: 4 }}>{k.label}</div>
          </div>
        ))}
      </div>

      {/* Rate donuts */}
      <div className="card" style={{ display: 'flex', gap: '1.5rem', flexWrap: 'wrap', justifyContent: 'space-around', marginBottom: '1.25rem' }}>
        <Donut value={overall.resolved} total={overall.total} color="#22c55e" label="Resolution Rate" />
        <Donut value={overall.overdue} total={overall.total} color="#ef4444" label="Overdue Rate" />
        <Donut value={overall.disputed} total={overall.total} color="#8b5cf6" label="Dispute / Reopen Rate" />
        <Donut value={overall.in_progress} total={overall.total} color="#3b82d4" label="Being Actioned" />
      </div>

      {/* Tabs */}
      <div className="tabs">
        {(['overview', 'agencies', 'trends', 'overdue', 'heatmap'] as const).map(t => (
          <button key={t} className={`tab-btn${tab === t ? ' active' : ''}`} onClick={() => setTab(t)}>
            {{ overview: '📊 Overview', agencies: '🏢 By Agency', trends: '📈 Trends', overdue: '⚠ Overdue', heatmap: '🗺 Heat Map' }[t]}
          </button>
        ))}
      </div>

      {/* ── Overview tab ──────────────────────────────────────────────────────── */}
      {tab === 'overview' && (
        <div className="row" style={{ alignItems: 'flex-start', flexWrap: 'wrap' }}>
          <div className="card" style={{ flex: '1 1 260px' }}>
            <div className="section-title">Reports by Category</div>
            <BarChart
              data={category_breakdown}
              valueKey="count"
              labelKey="category"
              colorFn={d => CAT_COLORS[d.category] ?? '#3b82d4'}
            />
          </div>
          <div className="card" style={{ flex: '1 1 260px' }}>
            <div className="section-title">Agency Performance at a Glance</div>
            {agency_stats.filter(a => a.total_reports > 0).map(a => (
              <div key={a.agency} style={{ marginBottom: '1rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.88rem', marginBottom: 3 }}>
                  <strong>{AGENCY_LABELS[a.agency] ?? a.agency}</strong>
                  <span className="muted">{a.total_reports} reports</span>
                </div>
                <SlaBar met={a.sla_met_rate} target={a.sla_target_hours} />
                <div style={{ display: 'flex', gap: '0.75rem', fontSize: '0.78rem', color: '#57606a', marginTop: 3 }}>
                  <span>Resolution: {pct(a.resolution_rate)}</span>
                  <span>Avg resp: {fmtHours(a.avg_response_hours)}</span>
                  <span style={{ color: a.overdue > 0 ? '#ef4444' : '#57606a' }}>Overdue: {a.overdue}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── Agencies tab ──────────────────────────────────────────────────────── */}
      {tab === 'agencies' && (
        <div>
          {agency_stats.filter(a => a.total_reports > 0).map(a => (
            <div key={a.agency} className="card" style={{ borderLeft: `4px solid ${AGENCY_COLORS[a.agency] ?? '#3b82d4'}` }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '0.5rem' }}>
                <div>
                  <strong style={{ fontSize: '1rem' }}>{AGENCY_LABELS[a.agency] ?? a.agency}</strong>
                  <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginTop: 6 }}>
                    {[
                      { l: 'Reports', v: a.total_reports, c: '#1f2328' },
                      { l: 'Resolved', v: a.resolved, c: '#22c55e' },
                      { l: 'Overdue', v: a.overdue, c: a.overdue > 0 ? '#ef4444' : '#57606a' },
                      { l: 'Disputed', v: a.disputed, c: a.disputed > 0 ? '#8b5cf6' : '#57606a' },
                    ].map(s => (
                      <div key={s.l} style={{ background: '#f7f8fa', borderRadius: 6, padding: '4px 10px', textAlign: 'center', border: '1px solid #e5e7eb' }}>
                        <div style={{ fontSize: '1.1rem', fontWeight: 700, color: s.c }}>{s.v}</div>
                        <div style={{ fontSize: '0.72rem', color: '#57606a' }}>{s.l}</div>
                      </div>
                    ))}
                  </div>
                </div>
                <div style={{ minWidth: 220 }}>
                  <div style={{ fontSize: '0.82rem', marginBottom: 4 }}>SLA compliance (target: {a.sla_target_hours}h)</div>
                  <SlaBar met={a.sla_met_rate} target={a.sla_target_hours} />
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.25rem', marginTop: 8, fontSize: '0.82rem' }}>
                    <span className="muted">Avg response</span><strong>{fmtHours(a.avg_response_hours)}</strong>
                    <span className="muted">Avg resolution</span><strong>{fmtHours(a.avg_resolution_hours)}</strong>
                    <span className="muted">Resolution rate</span><strong>{pct(a.resolution_rate)}</strong>
                    <span className="muted">Dispute rate</span><strong>{pct(a.dispute_rate)}</strong>
                  </div>
                </div>
              </div>
            </div>
          ))}
          {agency_stats.every(a => a.total_reports === 0) && (
            <p className="muted">No reports have been assigned to agencies yet.</p>
          )}
        </div>
      )}

      {/* ── Trends tab ────────────────────────────────────────────────────────── */}
      {tab === 'trends' && (
        <div>
          <div className="card">
            <div className="section-title">Weekly Submission & Resolution (last 12 weeks)</div>
            <TrendChart data={trend_weekly} />
            {trend_weekly.length === 0 && <p className="muted">Not enough data yet — submit some reports first.</p>}
          </div>
          <div className="card">
            <div className="section-title">Agency Resolution Rate Comparison</div>
            <BarChart
              data={agency_stats.filter(a => a.total_reports > 0).map(a => ({
                label: AGENCY_LABELS[a.agency]?.split(' ')[0] ?? a.agency,
                rate: Math.round(a.resolution_rate * 100),
                agency: a.agency,
              }))}
              valueKey="rate"
              labelKey="label"
              colorFn={d => AGENCY_COLORS[d.agency] ?? '#3b82d4'}
            />
            <p className="muted" style={{ marginTop: 6, fontSize: '0.8rem' }}>Values shown as % resolved.</p>
          </div>
        </div>
      )}

      {/* ── Overdue tab ───────────────────────────────────────────────────────── */}
      {tab === 'overdue' && (
        <div>
          <p className="muted" style={{ marginBottom: '0.75rem' }}>
            Reports that have exceeded their agency's service-level target without being resolved.
            Locations are approximate (±500 m) to protect reporter privacy.
          </p>
          {overdue_reports.length === 0
            ? <div className="card"><p className="muted">🎉 No overdue reports right now.</p></div>
            : overdue_reports.map(r => (
              <div key={r.id} className="card" style={{ borderLeft: '4px solid #ef4444' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div>
                    <strong>#{r.id}</strong> <span className={`badge badge-${r.urgency ?? 'low'}`}>{r.urgency}</span>
                    {' '}<span className="badge badge-pending">{CAT_LABELS[r.category] ?? r.category}</span>
                    <p style={{ margin: '4px 0 0', fontSize: '0.9rem' }}>{r.description}</p>
                    <div className="muted" style={{ marginTop: 2, fontSize: '0.8rem' }}>
                      Agency: {AGENCY_LABELS[r.agency] ?? r.agency} · Submitted: {new Date(r.created_at).toLocaleDateString()}
                    </div>
                  </div>
                  <div style={{ textAlign: 'right', fontSize: '0.85rem' }}>
                    <div style={{ color: '#ef4444', fontWeight: 700, fontSize: '1.1rem' }}>{fmtHours(r.age_hours)}</div>
                    <div className="muted">age / SLA {r.sla_hours}h</div>
                    <div style={{ color: '#ef4444', fontSize: '0.78rem', marginTop: 2 }}>
                      +{fmtHours(r.age_hours - r.sla_hours)} overdue
                    </div>
                  </div>
                </div>
              </div>
            ))
          }
        </div>
      )}

      {/* ── Heatmap tab ───────────────────────────────────────────────────────── */}
      {tab === 'heatmap' && (
        <div>
          <div className="card">
            <div className="section-title">Neighbourhoods with Unresolved Issues</div>
            <p className="muted" style={{ marginBottom: '0.75rem', fontSize: '0.85rem' }}>
              Each bubble represents a ~500 m grid square. Bubble size ∝ open report count. Colour = dominant category.
              Hover a bubble for details.
            </p>
            <HeatmapGrid hotspots={neighbourhood_hotspots} />
          </div>
          <div className="card" style={{ marginTop: '0.75rem' }}>
            <div className="section-title">Top 10 Problem Areas</div>
            {neighbourhood_hotspots.slice(0, 10).map((h, i) => {
              const topCat = Object.entries(h.categories).sort((a, b) => b[1] - a[1])[0];
              return (
                <div key={i} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                  padding: '0.4rem 0', borderBottom: '1px solid #f3f4f6', fontSize: '0.88rem' }}>
                  <span>
                    <span style={{ color: CAT_COLORS[topCat?.[0]] ?? '#3b82d4', fontWeight: 600 }}>■ </span>
                    {h.lat.toFixed(3)}°, {h.lng.toFixed(3)}°
                    <span className="muted" style={{ marginLeft: 8 }}>
                      {topCat ? `${CAT_LABELS[topCat[0]] ?? topCat[0]} (${topCat[1]})` : ''}
                    </span>
                  </span>
                  <span style={{ fontWeight: 700, color: h.count > 5 ? '#ef4444' : '#f59e0b' }}>
                    {h.count} open
                  </span>
                </div>
              );
            })}
            {neighbourhood_hotspots.length === 0 && <p className="muted">No open issues to map.</p>}
          </div>
        </div>
      )}
    </div>
  );
}
