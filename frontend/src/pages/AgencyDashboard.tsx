import { useEffect, useState } from 'react';
import type { WorkOrder, Report } from '../types';
import { AGENCY_LABELS, STATUS_LABELS } from '../types';
import { getWorkOrders, getReport, updateWorkOrder, reviewReport, uploadAfterPhoto, disputeResolution } from '../api';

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

export default function AgencyDashboard() {
  const [agency, setAgency] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [workOrders, setWorkOrders] = useState<WOWithReport[]>([]);
  const [loading, setLoading] = useState(false);
  const [heldReports, setHeldReports] = useState<Report[]>([]);
  const [activeTab, setActiveTab] = useState<'inbox' | 'held'>('inbox');

  const load = async () => {
    setLoading(true);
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

      // Load held reports for dispatcher tab
      if (!agency || agency === 'dispatcher') {
        const all = await fetch('/reports?status=pending_review').then((r) => r.json()).catch(() => []);
        setHeldReports(Array.isArray(all) ? all : []);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, [agency, statusFilter]);

  const handleStatus = async (wo: WOWithReport, newStatus: string) => {
    await updateWorkOrder(wo.id, newStatus);
    load();
  };

  const handleReview = async (reportId: number, approve: boolean) => {
    await reviewReport(reportId, approve);
    load();
  };

  const handleAfterPhoto = async (wo: WOWithReport) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.onchange = async () => {
      const file = input.files?.[0];
      if (!file) return;
      const result = await uploadAfterPhoto(wo.report_id, file);
      alert(`After photo: ${result.passed ? '✅ Passed' : '❌ Failed'} — ${result.reason}`);
      load();
    };
    input.click();
  };

  const handleDispute = async (wo: WOWithReport) => {
    const reason = prompt('Describe why you are disputing this resolution:');
    if (!reason) return;
    await disputeResolution(wo.report_id, reason);
    load();
  };

  return (
    <div>
      <h2>Agency Dashboard</h2>

      <div style={{ display: 'flex', gap: '0.75rem', marginBottom: '1.25rem', flexWrap: 'wrap' }}>
        <select value={agency} onChange={(e) => setAgency(e.target.value)}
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
        <button className={`tab-btn${activeTab === 'held' ? ' active' : ''}`} onClick={() => setActiveTab('held')}>
          Held for Review ({heldReports.length})
        </button>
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

      {activeTab === 'held' && (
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
