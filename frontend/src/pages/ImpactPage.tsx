import { useEffect, useState } from 'react';
import axios from 'axios';
import CommunityVerify from '../components/CommunityVerify';

// ── Types ──────────────────────────────────────────────────────────────────────
interface ImpactData {
  generated_at: string;
  total_reports: number;
  open_reports: number;
  resolved_reports: number;
  overdue_reports: number;
  avg_response_hours: number | null;
  avg_resolution_hours: number | null;
  resolution_rate: number;
  dispute_reopen_rate: number;
  dispute_count: number;
  total_community_supporters: number;
  community_verifications: { total: number; by_verdict: Record<string, number> };
  accessibility_issues: number;
  recurring_issues: number;
  priority_distribution: Record<string, number>;
  top_priority_reports: TopReport[];
  agency_stats: AgencyStat[];
  category_breakdown: { category: string; count: number }[];
  trend_weekly: TrendItem[];
  neighbourhood_hotspots: Hotspot[];
  sla_targets: Record<string, number>;
}
interface TopReport {
  id: number; description: string; category: string; agency: string;
  urgency: string; priority_score: number; priority_reason: string | null;
  supporter_count: number; is_accessibility: boolean; is_recurring: boolean;
  age_hours: number; latitude: number; longitude: number; created_at: string;
}
interface AgencyStat { agency: string; total: number; resolved: number; overdue: number; resolution_rate: number; }
interface TrendItem { week: string; submitted: number; resolved: number; accessibility: number; }
interface Hotspot { lat: number; lng: number; count: number; categories: Record<string, number>; max_priority: number; }

// ── Constants ──────────────────────────────────────────────────────────────────
const AGENCY_LABELS: Record<string, string> = {
  waste_disposal: 'Waste Disposal', public_works: 'Public Works',
  electric_utility: 'Electric Utility', police: 'Police', dispatcher: 'Dispatcher',
};
const CAT_LABELS: Record<string, string> = {
  waste: 'Waste', roads: 'Roads', power: 'Power', safety: 'Safety', unsure: 'Unsure',
};
const CAT_COLORS: Record<string, string> = {
  waste: '#22c55e', roads: '#3b82f6', power: '#f59e0b', safety: '#ef4444', unsure: '#8b5cf6',
};
const PRIORITY_COLORS: Record<string, string> = {
  critical: '#dc2626', high: '#ef4444', medium: '#f59e0b', low: '#6b7280', unscored: '#d1d5db',
};
const AGENCY_COLORS: Record<string, string> = {
  waste_disposal: '#22c55e', public_works: '#3b82f6', electric_utility: '#f59e0b',
  police: '#ef4444', dispatcher: '#8b5cf6',
};

function fmtH(h: number | null) {
  if (h === null || h === undefined) return '—';
  return h < 24 ? `${h.toFixed(1)}h` : `${(h / 24).toFixed(1)}d`;
}
function pct(r: number) { return `${Math.round(r * 100)}%`; }

// ── SVG mini charts ────────────────────────────────────────────────────────────

function StackedBar({ data }: { data: { label: string; value: number; color: string }[] }) {
  const total = data.reduce((s, d) => s + d.value, 0);
  if (!total) return <p className="muted">No data.</p>;
  return (
    <div>
      <div style={{ display: 'flex', height: 18, borderRadius: 4, overflow: 'hidden', marginBottom: 6 }}>
        {data.map(d => d.value > 0 ? (
          <div key={d.label} style={{ width: `${(d.value / total) * 100}%`, background: d.color }}
            title={`${d.label}: ${d.value}`} />
        ) : null)}
      </div>
      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', fontSize: '0.78rem' }}>
        {data.map(d => d.value > 0 ? (
          <span key={d.label} style={{ color: d.color, fontWeight: 600 }}>■ {d.label} {d.value}</span>
        ) : null)}
      </div>
    </div>
  );
}

function HBar({ value, max, color, label }: { value: number; max: number; color: string; label: string }) {
  const pctW = max > 0 ? Math.max(2, (value / max) * 100) : 0;
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
      <span style={{ width: 110, fontSize: '0.78rem', color: '#57606a', textAlign: 'right', flexShrink: 0 }}>{label}</span>
      <div style={{ flex: 1, background: '#e5e7eb', borderRadius: 4, height: 10 }}>
        <div style={{ width: `${pctW}%`, background: color, height: '100%', borderRadius: 4 }} />
      </div>
      <span style={{ fontSize: '0.78rem', minWidth: 24, fontWeight: 600 }}>{value}</span>
    </div>
  );
}

function TrendLine({ data }: { data: TrendItem[] }) {
  if (!data.length) return <p className="muted">Not enough data yet.</p>;
  const W = 460; const H = 130; const PAD = { l: 28, r: 8, t: 8, b: 24 };
  const iW = W - PAD.l - PAD.r; const iH = H - PAD.t - PAD.b;
  const maxV = Math.max(...data.flatMap(d => [d.submitted, d.resolved, d.accessibility]), 1);
  const xOf = (i: number) => PAD.l + (i / Math.max(data.length - 1, 1)) * iW;
  const yOf = (v: number) => PAD.t + iH - (v / maxV) * iH;
  const pts = (k: 'submitted' | 'resolved' | 'accessibility') =>
    data.map((d, i) => `${xOf(i)},${yOf(d[k])}`).join(' ');
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', display: 'block' }}>
      {[0, 0.5, 1].map(f => (
        <line key={f} x1={PAD.l} x2={W - PAD.r} y1={PAD.t + iH * (1 - f)} y2={PAD.t + iH * (1 - f)}
          stroke="#e5e7eb" strokeWidth={1} />
      ))}
      <polyline points={pts('submitted')} fill="none" stroke="#3b82d4" strokeWidth={2} />
      <polyline points={pts('resolved')} fill="none" stroke="#22c55e" strokeWidth={2} strokeDasharray="4 2" />
      <polyline points={pts('accessibility')} fill="none" stroke="#f59e0b" strokeWidth={1.5} strokeDasharray="2 2" />
      {data.map((d, i) => i % Math.max(1, Math.floor(data.length / 6)) === 0
        ? <text key={i} x={xOf(i)} y={H - 4} fontSize={9} fill="#57606a" textAnchor="middle">{d.week.slice(5)}</text>
        : null
      )}
      <rect x={PAD.l} y={2} width={8} height={3} fill="#3b82d4" />
      <text x={PAD.l + 11} y={8} fontSize={8} fill="#3b82d4">Submitted</text>
      <rect x={PAD.l + 72} y={2} width={8} height={3} fill="#22c55e" />
      <text x={PAD.l + 83} y={8} fontSize={8} fill="#22c55e">Resolved</text>
      <rect x={PAD.l + 142} y={2} width={8} height={3} fill="#f59e0b" />
      <text x={PAD.l + 153} y={8} fontSize={8} fill="#f59e0b">Accessibility</text>
    </svg>
  );
}

function Donut({ value, total, color, label }: { value: number; total: number; color: string; label: string }) {
  const r = 32; const cx = 40; const cy = 40;
  const circ = 2 * Math.PI * r;
  const frac = total > 0 ? Math.min(1, value / total) : 0;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4, minWidth: 82 }}>
      <svg viewBox="0 0 80 80" style={{ width: 80 }}>
        <circle cx={cx} cy={cy} r={r} fill="none" stroke="#e5e7eb" strokeWidth={9} />
        <circle cx={cx} cy={cy} r={r} fill="none" stroke={color} strokeWidth={9}
          strokeDasharray={`${frac * circ} ${circ}`} strokeLinecap="round"
          transform={`rotate(-90 ${cx} ${cy})`} />
        <text x={cx} y={cy + 5} textAnchor="middle" fontSize={12} fontWeight={700} fill="#1f2328">
          {Math.round(frac * 100)}%
        </text>
      </svg>
      <span style={{ fontSize: 10, color: '#57606a', textAlign: 'center' }}>{label}</span>
    </div>
  );
}

function PriorityScore({ score, reason }: { score: number; reason: string | null }) {
  const color = score >= 75 ? '#dc2626' : score >= 50 ? '#ef4444' : score >= 30 ? '#f59e0b' : '#6b7280';
  const tier = score >= 75 ? 'Critical' : score >= 50 ? 'High' : score >= 30 ? 'Medium' : 'Low';
  return (
    <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
      <div style={{
        background: color + '18', border: `2px solid ${color}`, borderRadius: 8,
        padding: '2px 10px', fontWeight: 800, fontSize: '1.1rem', color, minWidth: 52, textAlign: 'center',
      }}>
        {Math.round(score)}
      </div>
      <div>
        <span style={{ fontSize: '0.78rem', fontWeight: 700, color }}>{tier} Priority</span>
        {reason && <p className="muted" style={{ margin: '1px 0 0', fontSize: '0.76rem' }}>{reason}</p>}
      </div>
    </div>
  );
}

// ── Main page ──────────────────────────────────────────────────────────────────
export default function ImpactPage() {
  const [data, setData] = useState<ImpactData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [tab, setTab] = useState<'overview' | 'priority' | 'agency' | 'trends' | 'verify' | 'map'>('overview');
  const [verifyId, setVerifyId] = useState('');

  const load = () => {
    setLoading(true);
    axios.get('/impact')
      .then(r => setData(r.data))
      .catch(e => setError(e?.response?.data?.detail ?? 'Failed to load impact data.'))
      .finally(() => setLoading(false));
  };
  useEffect(load, []);

  if (loading) return <div style={{ padding: '2rem', textAlign: 'center' }}><span className="spinner" /> Loading…</div>;
  if (error) return <div className="error-msg" style={{ margin: '2rem' }}>{error}</div>;
  if (!data) return null;

  const pd = data.priority_distribution;
  const priorityData = [
    { label: 'Critical', value: pd.critical, color: PRIORITY_COLORS.critical },
    { label: 'High', value: pd.high, color: PRIORITY_COLORS.high },
    { label: 'Medium', value: pd.medium, color: PRIORITY_COLORS.medium },
    { label: 'Low', value: pd.low, color: PRIORITY_COLORS.low },
    { label: 'Unscored', value: pd.unscored, color: PRIORITY_COLORS.unscored },
  ];
  const maxAgency = Math.max(...data.agency_stats.map(a => a.total), 1);

  return (
    <div>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1.25rem', flexWrap: 'wrap', gap: '0.75rem' }}>
        <div>
          <h2 style={{ margin: 0 }}>Civic Impact Dashboard</h2>
          <p className="muted" style={{ margin: '4px 0 0' }}>
            Is your community being heard and helped? · <span style={{ fontSize: '0.78rem' }}>Updated {new Date(data.generated_at).toLocaleString()}</span>
          </p>
        </div>
        <button className="btn btn-secondary btn-sm" onClick={load}>↻ Refresh</button>
      </div>

      {/* KPI strip */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: '0.6rem', marginBottom: '1.25rem' }}>
        {[
          { label: 'Total Reports', value: data.total_reports, color: '#1f2328' },
          { label: 'Open', value: data.open_reports, color: '#3b82d4' },
          { label: 'Resolved', value: data.resolved_reports, color: '#22c55e' },
          { label: 'Overdue', value: data.overdue_reports, color: '#ef4444' },
          { label: 'Supporters', value: data.total_community_supporters, color: '#f59e0b' },
          { label: 'Accessibility', value: data.accessibility_issues, color: '#8b5cf6' },
          { label: 'Recurring', value: data.recurring_issues, color: '#ec4899' },
          { label: 'Disputed/Re-opened', value: data.dispute_count, color: '#6b7280' },
        ].map(k => (
          <div key={k.label} className="card" style={{ textAlign: 'center', padding: '0.75rem 0.4rem' }}>
            <div style={{ fontSize: '1.75rem', fontWeight: 800, color: k.color, lineHeight: 1 }}>{k.value}</div>
            <div style={{ fontSize: '0.72rem', color: '#57606a', marginTop: 3, lineHeight: 1.3 }}>{k.label}</div>
          </div>
        ))}
      </div>

      {/* Rate donuts */}
      <div className="card" style={{ display: 'flex', gap: '1.25rem', flexWrap: 'wrap', justifyContent: 'space-around', marginBottom: '1.25rem' }}>
        <Donut value={data.resolved_reports} total={data.total_reports} color="#22c55e" label="Resolution Rate" />
        <Donut value={data.overdue_reports} total={data.total_reports} color="#ef4444" label="Overdue Rate" />
        <Donut value={data.dispute_count} total={data.total_reports} color="#8b5cf6" label="Dispute / Reopen" />
        <Donut value={data.accessibility_issues} total={data.total_reports} color="#f59e0b" label="Accessibility Issues" />
        <Donut value={data.community_verifications.total} total={data.total_reports} color="#3b82d4" label="Community Verified" />
      </div>

      {/* Avg times */}
      <div className="card" style={{ display: 'flex', gap: '2rem', flexWrap: 'wrap', marginBottom: '1.25rem' }}>
        {[
          { label: 'Avg Response Time', value: fmtH(data.avg_response_hours), sub: 'Report → Work order created', color: '#3b82d4' },
          { label: 'Avg Resolution Time', value: fmtH(data.avg_resolution_hours), sub: 'Report → Marked resolved', color: '#22c55e' },
          { label: 'Verifications Collected', value: String(data.community_verifications.total), sub: 'Community verify responses', color: '#f59e0b' },
        ].map(s => (
          <div key={s.label} style={{ flex: '1 1 140px', textAlign: 'center' }}>
            <div style={{ fontSize: '1.6rem', fontWeight: 800, color: s.color }}>{s.value}</div>
            <div style={{ fontSize: '0.82rem', fontWeight: 600, color: '#1f2328' }}>{s.label}</div>
            <div className="muted" style={{ fontSize: '0.72rem' }}>{s.sub}</div>
          </div>
        ))}
      </div>

      {/* Tabs */}
      <div className="tabs">
        {([['overview', '📊 Overview'], ['priority', '🎯 Priority'], ['agency', '🏢 By Agency'],
           ['trends', '📈 Trends'], ['verify', '✅ Community Verify'], ['map', '🗺 Map']] as const).map(([t, lbl]) => (
          <button key={t} className={`tab-btn${tab === t ? ' active' : ''}`} onClick={() => setTab(t)}>{lbl}</button>
        ))}
      </div>

      {/* ── Overview ─────────────────────────────────────────────────────────── */}
      {tab === 'overview' && (
        <div className="row" style={{ flexWrap: 'wrap', alignItems: 'flex-start' }}>
          <div className="card" style={{ flex: '1 1 240px' }}>
            <div className="section-title">Open vs Resolved</div>
            <StackedBar data={[
              { label: 'Resolved', value: data.resolved_reports, color: '#22c55e' },
              { label: 'In Progress', value: data.open_reports - data.overdue_reports, color: '#3b82d4' },
              { label: 'Overdue', value: data.overdue_reports, color: '#ef4444' },
            ]} />
          </div>
          <div className="card" style={{ flex: '1 1 240px' }}>
            <div className="section-title">By Category</div>
            {data.category_breakdown.map(c => (
              <HBar key={c.category} label={CAT_LABELS[c.category] ?? c.category}
                value={c.count} max={data.total_reports} color={CAT_COLORS[c.category] ?? '#3b82d4'} />
            ))}
          </div>
          <div className="card" style={{ flex: '1 1 240px' }}>
            <div className="section-title">Priority Distribution</div>
            <StackedBar data={priorityData} />
            <div style={{ marginTop: '0.75rem' }}>
              {priorityData.filter(p => p.value > 0).map(p => (
                <div key={p.label} style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.82rem', padding: '2px 0' }}>
                  <span style={{ color: p.color, fontWeight: 600 }}>{p.label}</span>
                  <span>{p.value} ({Math.round(p.value / data.total_reports * 100)}%)</span>
                </div>
              ))}
            </div>
          </div>
          <div className="card" style={{ flex: '1 1 240px' }}>
            <div className="section-title">Community Verifications</div>
            {data.community_verifications.total === 0
              ? <p className="muted">No verifications submitted yet.</p>
              : (
                <StackedBar data={Object.entries(data.community_verifications.by_verdict).map(([k, v]) => ({
                  label: k.replace(/_/g, ' '), value: v,
                  color: k === 'fixed' ? '#22c55e' : k === 'still_problem' ? '#ef4444' : k === 'partially_fixed' ? '#f59e0b' : '#8b5cf6',
                }))} />
              )
            }
          </div>
        </div>
      )}

      {/* ── Priority ─────────────────────────────────────────────────────────── */}
      {tab === 'priority' && (
        <div>
          <div className="card" style={{ marginBottom: '0.75rem' }}>
            <div className="section-title">How priority is calculated</div>
            <p className="muted" style={{ fontSize: '0.85rem', margin: 0 }}>
              Each open report receives a 0–100 priority score based on:
              <strong> safety risk (30 pts)</strong>, <strong>community supporters (20 pts)</strong>,{' '}
              <strong>overdue pressure (20 pts)</strong>, <strong>accessibility impact (15 pts)</strong>,{' '}
              <strong>recurring issue (10 pts)</strong>, <strong>proximity to schools/hospitals/transit (5 pts)</strong>.
              The score and its breakdown are shown transparently on each report.
            </p>
          </div>
          {data.top_priority_reports.length === 0
            ? <p className="muted">No high-priority open reports at this time.</p>
            : data.top_priority_reports.map(r => (
              <div key={r.id} className={`card${r.priority_score >= 75 ? ' emergency' : ''}`}
                style={{ borderLeft: `4px solid ${r.priority_score >= 75 ? '#dc2626' : r.priority_score >= 50 ? '#ef4444' : '#f59e0b'}` }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div style={{ flex: 1 }}>
                    <strong>#{r.id}</strong>{' '}
                    {r.is_accessibility && <span className="badge badge-pending">♿ Accessibility</span>}{' '}
                    {r.is_recurring && <span className="badge badge-new">🔁 Recurring</span>}{' '}
                    <span className={`badge badge-${r.urgency ?? 'low'}`}>{r.urgency}</span>
                    <p style={{ margin: '4px 0', fontSize: '0.9rem' }}>{r.description}</p>
                    <div className="muted" style={{ fontSize: '0.78rem' }}>
                      {CAT_LABELS[r.category] ?? r.category} · {AGENCY_LABELS[r.agency] ?? r.agency} ·{' '}
                      👍 {r.supporter_count} · Age: {fmtH(r.age_hours)}
                    </div>
                  </div>
                  <PriorityScore score={r.priority_score} reason={r.priority_reason} />
                </div>
              </div>
            ))
          }
        </div>
      )}

      {/* ── Agency ───────────────────────────────────────────────────────────── */}
      {tab === 'agency' && (
        <div>
          {data.agency_stats.filter(a => a.total > 0).map(a => (
            <div key={a.agency} className="card"
              style={{ borderLeft: `4px solid ${AGENCY_COLORS[a.agency] ?? '#3b82d4'}` }}>
              <strong>{AGENCY_LABELS[a.agency] ?? a.agency}</strong>
              <div style={{ marginTop: 8 }}>
                <HBar label="Total" value={a.total} max={maxAgency} color={AGENCY_COLORS[a.agency] ?? '#3b82d4'} />
                <HBar label="Resolved" value={a.resolved} max={maxAgency} color="#22c55e" />
                <HBar label="Overdue" value={a.overdue} max={maxAgency} color="#ef4444" />
              </div>
              <div style={{ display: 'flex', gap: '1rem', fontSize: '0.82rem', marginTop: 6 }}>
                <span>Resolution: <strong>{pct(a.resolution_rate)}</strong></span>
                {a.overdue > 0 && <span style={{ color: '#ef4444' }}>Overdue: <strong>{a.overdue}</strong></span>}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* ── Trends ───────────────────────────────────────────────────────────── */}
      {tab === 'trends' && (
        <div className="card">
          <div className="section-title">12-Week Trend</div>
          <TrendLine data={data.trend_weekly} />
          <p className="muted" style={{ fontSize: '0.78rem', marginTop: 4 }}>
            Blue = submitted · Green dashed = resolved · Orange dashed = accessibility issues
          </p>
        </div>
      )}

      {/* ── Community Verify ─────────────────────────────────────────────────── */}
      {tab === 'verify' && (
        <div style={{ maxWidth: 540 }}>
          <div className="card">
            <div className="section-title">Verify a Report</div>
            <p className="muted" style={{ fontSize: '0.85rem' }}>
              Enter a report ID to confirm whether the issue was actually fixed. After an agency marks an issue resolved,
              nearby residents can verify the outcome. 3+ responses trigger a community verdict.
            </p>
            <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem' }}>
              <input
                type="number"
                placeholder="Report ID"
                value={verifyId}
                onChange={e => setVerifyId(e.target.value)}
                style={{ flex: 1, border: '1px solid #e5e7eb', borderRadius: 6, padding: '6px 10px' }}
              />
              <button className="btn btn-primary btn-sm" onClick={() => {}} disabled={!verifyId}>
                Load
              </button>
            </div>
            {verifyId && parseInt(verifyId) > 0 && (
              <CommunityVerify reportId={parseInt(verifyId)} />
            )}
          </div>
          <div className="card">
            <div className="section-title">Recent high-priority reports to verify</div>
            {data.top_priority_reports.slice(0, 5).map(r => (
              <div key={r.id} style={{ padding: '0.5rem 0', borderBottom: '1px solid #f3f4f6' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div>
                    <strong>#{r.id}</strong> <span className="muted">— {r.description.slice(0, 60)}</span>
                  </div>
                  <button className="btn btn-secondary btn-sm" onClick={() => setVerifyId(String(r.id))}>Verify</button>
                </div>
                {verifyId === String(r.id) && <CommunityVerify reportId={r.id} />}
              </div>
            ))}
            {data.top_priority_reports.length === 0 && <p className="muted">No reports to verify yet.</p>}
          </div>
        </div>
      )}

      {/* ── Map (hotspots) ───────────────────────────────────────────────────── */}
      {tab === 'map' && (
        <div className="card">
          <div className="section-title">Neighbourhoods with Unresolved Issues</div>
          <p className="muted" style={{ fontSize: '0.82rem', marginBottom: '0.75rem' }}>
            Each bubble = ~500 m grid square. Bubble size ∝ open reports. Colour = dominant category. Brightness ∝ max priority score. Hover for detail.
          </p>
          {data.neighbourhood_hotspots.length === 0
            ? <p className="muted">No open issues to display.</p>
            : (() => {
              const hs = data.neighbourhood_hotspots;
              const W = 500; const H = 240; const pad = 20;
              const lats = hs.map(h => h.lat); const lngs = hs.map(h => h.lng);
              const minLat = Math.min(...lats); const maxLat = Math.max(...lats);
              const minLng = Math.min(...lngs); const maxLng = Math.max(...lngs);
              const latR = maxLat - minLat || 0.01; const lngR = maxLng - minLng || 0.01;
              const maxCnt = Math.max(...hs.map(h => h.count), 1);
              const iW = W - pad * 2; const iH = H - pad * 2;
              return (
                <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', display: 'block' }}>
                  <rect x={pad} y={pad} width={iW} height={iH} fill="#f7f8fa" rx={4} />
                  {hs.map((h, i) => {
                    const x = pad + ((h.lng - minLng) / lngR) * iW;
                    const y = pad + ((maxLat - h.lat) / latR) * iH;
                    const r = Math.max(5, (h.count / maxCnt) * 22);
                    const topCat = Object.entries(h.categories).sort((a, b) => b[1] - a[1])[0]?.[0] ?? 'unsure';
                    const fill = CAT_COLORS[topCat] ?? '#3b82d4';
                    const alpha = 0.3 + Math.min(0.65, (h.max_priority / 100) * 0.65);
                    return (
                      <circle key={i} cx={x} cy={y} r={r} fill={fill} fillOpacity={alpha}
                        stroke={fill} strokeWidth={1} strokeOpacity={0.5}>
                        <title>{`${h.count} open · ${topCat} · priority ${Math.round(h.max_priority)}\n${Object.entries(h.categories).map(([k, v]) => `${k}: ${v}`).join(', ')}`}</title>
                      </circle>
                    );
                  })}
                </svg>
              );
            })()
          }
          <div className="section-title" style={{ marginTop: '1rem' }}>Top Problem Spots</div>
          {data.neighbourhood_hotspots.slice(0, 8).map((h, i) => {
            const topCat = Object.entries(h.categories).sort((a, b) => b[1] - a[1])[0];
            return (
              <div key={i} style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.85rem', padding: '4px 0', borderBottom: '1px solid #f3f4f6' }}>
                <span>
                  <span style={{ color: CAT_COLORS[topCat?.[0]] ?? '#3b82d4', marginRight: 4 }}>■</span>
                  {h.lat.toFixed(3)}°, {h.lng.toFixed(3)}°
                  <span className="muted" style={{ marginLeft: 8 }}>{topCat ? `${CAT_LABELS[topCat[0]] ?? topCat[0]} (${topCat[1]})` : ''}</span>
                </span>
                <span style={{ fontWeight: 700, color: h.count > 5 ? '#ef4444' : '#f59e0b' }}>{h.count} open</span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
