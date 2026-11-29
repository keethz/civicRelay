import { useEffect, useState } from 'react';
import { MapContainer, TileLayer, Marker, Popup } from 'react-leaflet';
import MarkerClusterGroup from 'react-leaflet-cluster';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import 'leaflet.markercluster/dist/MarkerCluster.css';
import 'leaflet.markercluster/dist/MarkerCluster.Default.css';
import type { Report } from '../types';
import { CATEGORY_LABELS, STATUS_LABELS, AGENCY_LABELS } from '../types';
import { getReports, supportReport } from '../api';

// Fix Leaflet default icon in Vite/webpack
delete (L.Icon.Default.prototype as any)._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png',
  iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png',
  shadowUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png',
});

const emergencyIcon = L.divIcon({
  className: '',
  html: '<div style="background:#dc2626;width:20px;height:20px;border-radius:50%;border:2px solid #fff;box-shadow:0 0 6px rgba(0,0,0,.4)"></div>',
  iconSize: [20, 20],
  iconAnchor: [10, 10],
});

function statusBadge(status: string) {
  const map: Record<string, string> = {
    new: 'badge-new', pending_review: 'badge-pending', accepted: 'badge-accepted',
    in_progress: 'badge-inprogress', resolved: 'badge-resolved', disputed: 'badge-disputed',
    duplicate: 'badge-duplicate',
  };
  return map[status] ?? 'badge-new';
}

export default function MapPage() {
  const [reports, setReports] = useState<Report[]>([]);
  const [loading, setLoading] = useState(true);
  const [filterStatus, setFilterStatus] = useState('');
  const [myToken] = useState(() => localStorage.getItem('civic_token') ?? crypto.randomUUID());

  useEffect(() => {
    localStorage.setItem('civic_token', myToken);
  }, [myToken]);

  const load = () => {
    setLoading(true);
    getReports(filterStatus ? { status: filterStatus } : {})
      .then(setReports)
      .finally(() => setLoading(false));
  };

  useEffect(load, [filterStatus]);

  const handleSupport = async (report: Report) => {
    try {
      const result = await supportReport(report.id, myToken);
      setReports((prev) => prev.map((r) => r.id === report.id ? { ...r, supporter_count: result.supporter_count } : r));
    } catch {
      alert('Already supported or error.');
    }
  };

  // Filter out safety reports held for review (no public pin per spec)
  const visible = reports.filter((r) => !r.held_for_review || r.status !== 'pending_review');

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
        <h2 style={{ margin: 0 }}>Live Issue Map</h2>
        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
          <select value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)}
            style={{ border: '1px solid #e5e7eb', borderRadius: 6, padding: '4px 8px', fontSize: '0.875rem' }}>
            <option value="">All statuses</option>
            {Object.entries(STATUS_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <button className="btn btn-secondary btn-sm" onClick={load}>↻ Refresh</button>
        </div>
      </div>

      {loading && <p className="muted"><span className="spinner" /> Loading…</p>}

      <div className="map-container">
        <MapContainer center={[40.7128, -74.006]} zoom={13} style={{ width: '100%', height: '100%' }}>
          <TileLayer
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
          />
          <MarkerClusterGroup chunkedLoading>
            {visible.map((r) => (
              <Marker
                key={r.id}
                position={[r.latitude, r.longitude]}
                icon={r.is_emergency ? emergencyIcon : new L.Icon.Default()}
              >
                <Popup maxWidth={260}>
                  <div style={{ fontSize: '0.85rem' }}>
                    <strong>#{r.id}</strong>&nbsp;
                    <span className={`badge ${statusBadge(r.status)}`}>{STATUS_LABELS[r.status] ?? r.status}</span>
                    {r.is_emergency && <span className="badge badge-emergency" style={{ marginLeft: 4 }}>Emergency</span>}
                    <p style={{ margin: '6px 0 4px' }}>{r.description}</p>
                    {r.category && <div className="muted">{CATEGORY_LABELS[r.category] ?? r.category}</div>}
                    {r.agency && <div className="muted">→ {AGENCY_LABELS[r.agency] ?? r.agency}</div>}
                    {r.policy_ref && <div className="muted">📘 {r.policy_ref}</div>}
                    {r.ai_confidence != null && (
                      <div className="muted">AI confidence: {Math.round(r.ai_confidence * 100)}%</div>
                    )}
                    <div style={{ marginTop: 6, display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span className="supporter-count">👍 {r.supporter_count}</span>
                      {r.status !== 'duplicate' && r.status !== 'resolved' && (
                        <button className="btn btn-secondary btn-sm" onClick={() => handleSupport(r)}>Support</button>
                      )}
                    </div>
                  </div>
                </Popup>
              </Marker>
            ))}
          </MarkerClusterGroup>
        </MapContainer>
      </div>

      <div style={{ marginTop: '1.25rem' }}>
        <div className="section-title">Recent Reports ({visible.length})</div>
        {visible.slice(0, 20).map((r) => (
          <div key={r.id} className={`card report-card${r.is_emergency ? ' emergency' : ''}`}>
            <div className="report-card-header">
              <div>
                <strong>#{r.id}</strong> — {r.description.slice(0, 100)}{r.description.length > 100 ? '…' : ''}
                <div className="report-card-meta">
                  <span className={`badge ${statusBadge(r.status)}`}>{STATUS_LABELS[r.status] ?? r.status}</span>
                  {r.urgency && <span className={`badge badge-${r.urgency}`}>{r.urgency}</span>}
                  {r.category && <span className="muted">{CATEGORY_LABELS[r.category]}</span>}
                  <span className="supporter-count">👍 {r.supporter_count}</span>
                </div>
              </div>
              <button className="btn btn-secondary btn-sm" onClick={() => handleSupport(r)} title="Support this report">+1</button>
            </div>
            {r.ai_reason && <p className="muted" style={{ marginTop: '0.4rem', marginBottom: 0 }}>AI: {r.ai_reason}</p>}
          </div>
        ))}
        {visible.length === 0 && !loading && <p className="muted">No reports yet.</p>}
      </div>
    </div>
  );
}
