import { useEffect, useState } from 'react';
import type { WorkOrder, Report } from '../types';
import { AGENCY_LABELS, STATUS_LABELS } from '../types';
import {
  getWorkOrders, getReport, getReports, updateWorkOrder, reviewReport, uploadAfterPhoto, disputeResolution,
  getSession, login, logout,
} from '../api';
import type { AuthSession } from '../api';

const AGENCIES = Object.entries(AGENCY_LABELS);
const STATUSES = ['new', 'accepted', 'in_progress', 'resolved', 'disputed'];

function statusBadge(status: string) {
  const map: Record<string, string> = {
    new: 'badge-new', pending_review: 'badge-pending', accepted: 'badge-accepted',
    in_progress: 'badge-inprogress', resolved: 'badge-resolved', disputed: 'badge-disputed',
  };
  return map[status] ?? 'badge-new';
}

interface WOWithReport extends WorkOrder {
  report?: Report;
}

// Local demo accounts created by backend/seed_data.py.
const DEMO_PASSWORD = 'civic-demo';
const DEMO_ACCOUNTS = [
  { username: 'dispatcher', label: 'Dispatcher', hint: 'All inboxes + held reports' },
  { username: 'admin', label: 'Admin', hint: 'Everything' },
  { username: 'waste_staff', label: 'Waste Disposal', hint: 'Agency staff' },
  { username: 'works_staff', label: 'Public Works', hint: 'Agency staff' },
  { username: 'utility_staff', label: 'Electric Utility', hint: 'Agency staff' },
  { username: 'police_staff', label: 'Police', hint: 'Agency staff' },
];

function errMsg(e: any): string {
  return e?.response?.data?.detail ?? e?.message ?? 'Request failed';
}

function SignIn({ onSignedIn }: { onSignedIn: (s: AuthSession) => void }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const doLogin = async (u: string, p: string) => {
    setBusy(true); setError('');
    try { onSignedIn(await login(u, p)); }
    catch (e) { setError(errMsg(e)); }
    finally { setBusy(false); }
  };

  return (
    <div className="card" style={{ maxWidth: 520, margin: '0 auto' }}>
      <h3 style={{ marginTop: 0 }}>Agency sign-in</h3>
      <p className="muted" style={{ marginTop: 0 }}>Demo accounts — one click to sign in:</p>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginBottom: '1rem' }}>
        {DEMO_ACCOUNTS.map((a) => (
          <button key={a.username} className="btn btn-secondary btn-sm" disabled={busy}
            onClick={() => doLogin(a.username, DEMO_PASSWORD)} style={{ textAlign: 'left' }}>
            <strong>{a.label}</strong><br /><span className="muted">{a.hint}</span>
          </button>
        ))}
      </div>
      <form onSubmit={(e) => { e.preventDefault(); doLogin(username, password); }}
        style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <input placeholder="Username" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
        <input placeholder="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        <button className="btn btn-primary btn-sm" disabled={busy || !username || !password}>Sign in</button>
      </form>
      {error && <p style={{ color: '#dc2626', marginBottom: 0 }}>{error}</p>}
    </div>
  );
}

export default function AgencyDashboard() {
  const [session, setSession] = useState<AuthSession | null>(getSession);

  useEffect(() => {
    const onExpired = () => setSession(null);
    window.addEventListener('civic-auth-expired', onExpired);
    return () => window.removeEventListener('civic-auth-expired', onExpired);
  }, []);

  if (!session) {
    return (
      <div>
        <h2>Agency Dashboard</h2>
        <SignIn onSignedIn={setSession} />
      </div>
    );
  }
  return <Dashboard session={session} onLogout={() => { logout(); setSession(null); }} />;
}

function Dashboard({ session, onLogout }: { session: AuthSession; onLogout: () => void }) {
  const isStaff = session.role === 'agency_staff';
  const canReview = session.role === 'dispatcher' || session.role === 'admin';
  const [agency, setAgency] = useState(isStaff ? session.agency ?? '' : '');
  const [error, setError] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [workOrders, setWorkOrders] = useState<WOWithReport[]>([]);
  const [loading, setLoading] = useState(false);
  const [heldReports, setHeldReports] = useState<Report[]>([]);
  const [activeTab, setActiveTab] = useState<'inbox' | 'held'>('inbox');

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const wos = await getWorkOrders({ agency: agency || undefined, status: statusFilter || undefined });
      // Fetch associated reports
      const enriched: WOWithReport[] = await Promise.all(
        wos.map(async (wo) => {
          try { return { ...wo, report: await getReport(wo.report_id) }; }
          catch { return wo; }
        })
      );
      setWorkOrders(enriched);

      // Held reports are only visible (and reviewable) for dispatchers/admins
      if (canReview) {
        setHeldReports(await getReports({ status: 'pending_review' }));
      }
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, [agency, statusFilter]);

  const handleStatus = async (wo: WOWithReport, newStatus: string) => {
    try { await updateWorkOrder(wo.id, newStatus); } catch (e) { setError(errMsg(e)); }
    load();
  };

  const handleReview = async (reportId: number, approve: boolean) => {
    try { await reviewReport(reportId, approve); } catch (e) { setError(errMsg(e)); }
    load();
  };

  const handleAfterPhoto = async (wo: WOWithReport) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.onchange = async () => {
      const file = input.files?.[0];
      if (!file) return;
      try {
        const result = await uploadAfterPhoto(wo.report_id, file);
        alert(`After photo: ${result.passed ? '✅ Passed' : '❌ Failed'} — ${result.reason}`);
      } catch (e) { setError(errMsg(e)); }
      load();
    };
    input.click();
  };

  const handleDispute = async (wo: WOWithReport) => {
    const reason = prompt('Describe why you are disputing this resolution:');
    if (!reason) return;
    try { await disputeResolution(wo.report_id, reason); } catch (e) { setError(errMsg(e)); }
    load();
  };

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
        <h2>Agency Dashboard</h2>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span className="muted">
            Signed in as <strong>{session.username}</strong> ({session.role.replace('_', ' ')}
            {session.agency ? ` · ${AGENCY_LABELS[session.agency] ?? session.agency}` : ''})
          </span>
          <button className="btn btn-secondary btn-sm" onClick={onLogout}>Sign out</button>
        </div>
      </div>

      {error && (
        <div className="card" style={{ borderColor: '#fecaca', background: '#fef2f2', color: '#991b1b' }}>
          {error}
        </div>
      )}

      <div style={{ display: 'flex', gap: '0.75rem', marginBottom: '1.25rem', flexWrap: 'wrap' }}>
        <select value={agency} onChange={(e) => setAgency(e.target.value)} disabled={isStaff}
          style={{ border: '1px solid #e5e7eb', borderRadius: 6, padding: '6px 10px' }}>
          <option value="">All agencies</option>
          {AGENCIES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}
          style={{ border: '1px solid #e5e7eb', borderRadius: 6, padding: '6px 10px' }}>
          <option value="">All statuses</option>
          {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABELS[s]}</option>)}
        </select>
        <button className="btn btn-secondary btn-sm" onClick={load}>↻ Refresh</button>
      </div>

      <div className="tabs">
        <button className={`tab-btn${activeTab === 'inbox' ? ' active' : ''}`} onClick={() => setActiveTab('inbox')}>
          Work Orders ({workOrders.length})
        </button>
        {canReview && (
          <button className={`tab-btn${activeTab === 'held' ? ' active' : ''}`} onClick={() => setActiveTab('held')}>
            Held for Review ({heldReports.length})
          </button>
        )}
      </div>

      {loading && <p className="muted"><span className="spinner" /> Loading…</p>}

      {activeTab === 'inbox' && (
        <>
          {workOrders.length === 0 && !loading && <p className="muted">No work orders found.</p>}
          {workOrders.map((wo) => (
            <div key={wo.id} className="card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '1rem' }}>
                <div>
                  <strong>WO #{wo.id}</strong> — Report #{wo.report_id}
                  <div style={{ marginTop: 4, display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    <span className={`badge ${statusBadge(wo.status)}`}>{STATUS_LABELS[wo.status] ?? wo.status}</span>
                    <span className="muted">{AGENCY_LABELS[wo.agency] ?? wo.agency}</span>
                  </div>
                  {wo.report && (
                    <p style={{ margin: '6px 0 0', fontSize: '0.9rem' }}>{wo.report.description}</p>
                  )}
                  {wo.report?.ai_reason && (
                    <p className="muted" style={{ margin: '2px 0 0' }}>AI: {wo.report.ai_reason}</p>
                  )}
                  {wo.report?.policy_ref && (
                    <p className="muted" style={{ margin: '2px 0 0' }}>📘 Policy: {wo.report.policy_ref}</p>
                  )}
                  {wo.notes && <p className="muted" style={{ margin: '2px 0 0' }}>Notes: {wo.notes}</p>}
                </div>
                <div style={{ display: 'flex', gap: 6, flexDirection: 'column', minWidth: 130 }}>
                  <select
                    value={wo.status}
                    onChange={(e) => handleStatus(wo, e.target.value)}
                    style={{ border: '1px solid #e5e7eb', borderRadius: 6, padding: '4px 6px', fontSize: '0.82rem' }}
                  >
                    {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABELS[s]}</option>)}
                  </select>
                  {wo.status === 'in_progress' && (
                    <button className="btn btn-success btn-sm" onClick={() => handleAfterPhoto(wo)}>
                      📷 Add After Photo
                    </button>
                  )}
                  {wo.status === 'resolved' && (
                    <button className="btn btn-danger btn-sm" onClick={() => handleDispute(wo)}>
                      ⚠ Dispute
                    </button>
                  )}
                </div>
              </div>
            </div>
          ))}
        </>
      )}

      {activeTab === 'held' && canReview && (
        <>
          <p className="muted" style={{ marginBottom: '0.75rem' }}>
            These reports are held for human review — typically safety issues or low-confidence AI routing.
          </p>
          {heldReports.length === 0 && !loading && <p className="muted">No reports pending review.</p>}
          {heldReports.map((r) => (
            <div key={r.id} className="card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '1rem' }}>
                <div>
                  <strong>Report #{r.id}</strong>
                  {r.is_emergency && <span className="badge badge-emergency" style={{ marginLeft: 6 }}>Emergency</span>}
                  <p style={{ margin: '4px 0', fontSize: '0.95rem' }}>{r.description}</p>
                  {r.policy_ref && <p className="muted" style={{ margin: 0 }}>📘 Policy: {r.policy_ref}</p>}
                  {r.ai_reason && <p className="muted" style={{ margin: 0 }}>AI: {r.ai_reason} (confidence: {r.ai_confidence !== null ? Math.round(r.ai_confidence * 100) + '%' : 'n/a'})</p>}
                </div>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button className="btn btn-success btn-sm" onClick={() => handleReview(r.id, true)}>✓ Approve</button>
                  <button className="btn btn-danger btn-sm" onClick={() => handleReview(r.id, false)}>✗ Reject</button>
                </div>
              </div>
            </div>
          ))}
        </>
      )}
    </div>
  );
}
