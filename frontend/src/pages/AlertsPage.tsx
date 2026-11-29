import { useEffect, useState } from 'react';
import { subscribeAlerts, getAlerts, markAlertSeen, getReport } from '../api';
import type { AlertNotification, Report } from '../types';
import { STATUS_LABELS } from '../types';

export default function AlertsPage() {
  const [token, setToken] = useState(() => localStorage.getItem('civic_alert_token') ?? '');
  const [lat, setLat] = useState('');
  const [lng, setLng] = useState('');
  const [radius, setRadius] = useState('500');
  const [notifications, setNotifications] = useState<(AlertNotification & { report?: Report })[]>([]);
  const [subscribing, setSubscribing] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const loadNotifs = async (t: string) => {
    if (!t) return;
    setLoading(true);
    try {
      const notifs = await getAlerts(t);
      const enriched = await Promise.all(
        notifs.map(async (n) => {
          try { return { ...n, report: await getReport(n.report_id) }; }
          catch { return n; }
        })
      );
      setNotifications(enriched);
    } catch {
      setNotifications([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { if (token) loadNotifs(token); }, [token]);

  const useLocation = () => {
    navigator.geolocation.getCurrentPosition(
      (p) => { setLat(String(p.coords.latitude)); setLng(String(p.coords.longitude)); },
      () => alert('Could not get location.')
    );
  };

  const subscribe = async () => {
    if (!lat || !lng) { setError('Please set a location first.'); return; }
    setError('');
    setSubscribing(true);
    try {
      const sub = await subscribeAlerts(Number(lat), Number(lng), Number(radius));
      localStorage.setItem('civic_alert_token', sub.subscriber_token);
      setToken(sub.subscriber_token);
      setNotifications([]);
    } catch (e: any) {
      setError(e?.response?.data?.detail ?? 'Subscription failed.');
    } finally {
      setSubscribing(false);
    }
  };

  const markSeen = async (n: AlertNotification) => {
    await markAlertSeen(token, n.id);
    setNotifications((prev) => prev.map((x) => x.id === n.id ? { ...x, seen: true } : x));
  };

  const unseen = notifications.filter((n) => !n.seen);

  return (
    <div style={{ maxWidth: 640 }}>
      <h2>Area Alerts</h2>
      <p className="muted">
        Subscribe to receive in-app notifications when reviewed civic reports appear near a location you choose.
        Your location is kept anonymous — neighbors only see an approximate pin.
      </p>

      {!token ? (
        <div className="card">
          <div className="section-title">Subscribe to alerts</div>
          <div className="form-group">
            <label>Latitude</label>
            <input type="number" step="any" value={lat} onChange={(e) => setLat(e.target.value)} placeholder="e.g. 40.7128" />
          </div>
          <div className="form-group">
            <label>Longitude</label>
            <input type="number" step="any" value={lng} onChange={(e) => setLng(e.target.value)} placeholder="e.g. -74.0060" />
          </div>
          <div className="form-group">
            <label>Alert radius (metres)</label>
            <input type="number" value={radius} onChange={(e) => setRadius(e.target.value)} min={50} max={10000} />
          </div>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
            <button className="btn btn-secondary btn-sm" onClick={useLocation} type="button">📍 Use my location</button>
            <button className="btn btn-primary" onClick={subscribe} disabled={subscribing} type="button">
              {subscribing ? <><span className="spinner" /> Subscribing…</> : 'Subscribe'}
            </button>
          </div>
          {error && <div className="error-msg" style={{ marginTop: '0.75rem' }}>{error}</div>}
        </div>
      ) : (
        <>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
            <span className="muted">Token: <code style={{ fontSize: '0.8rem' }}>{token.slice(0, 12)}…</code></span>
            <div style={{ display: 'flex', gap: '0.5rem' }}>
              <button className="btn btn-secondary btn-sm" onClick={() => loadNotifs(token)}>↻ Refresh</button>
              <button className="btn btn-secondary btn-sm" onClick={() => { setToken(''); localStorage.removeItem('civic_alert_token'); }}>Unsubscribe</button>
            </div>
          </div>

          {unseen.length > 0 && (
            <div style={{ background: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: 8, padding: '0.6rem 1rem', marginBottom: '0.75rem', fontSize: '0.9rem' }}>
              🔔 {unseen.length} new alert{unseen.length > 1 ? 's' : ''} in your area
            </div>
          )}

          {loading && <p className="muted"><span className="spinner" /> Loading…</p>}

          {notifications.length === 0 && !loading && (
            <p className="muted">No alerts yet. New reviewed reports in your radius will appear here.</p>
          )}

          {notifications.map((n) => (
            <div key={n.id} className={`card${n.seen ? '' : ' report-card'}`} style={{ opacity: n.seen ? 0.7 : 1 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '1rem' }}>
                <div>
                  <strong>Report #{n.report_id}</strong>
                  {!n.seen && <span className="badge badge-new" style={{ marginLeft: 6 }}>New</span>}
                  {n.report && (
                    <>
                      <p style={{ margin: '4px 0 0', fontSize: '0.9rem' }}>{n.report.description.slice(0, 120)}</p>
                      <div style={{ marginTop: 4, display: 'flex', gap: 6 }}>
                        <span className={`badge badge-${n.report.status?.replace('_', '') ?? 'new'}`}>
                          {STATUS_LABELS[n.report.status] ?? n.report.status}
                        </span>
                      </div>
                    </>
                  )}
                  <p className="muted" style={{ margin: '4px 0 0' }}>
                    {n.created_at ? new Date(n.created_at).toLocaleString() : ''}
                  </p>
                </div>
                {!n.seen && (
                  <button className="btn btn-secondary btn-sm" onClick={() => markSeen(n)}>Mark seen</button>
                )}
              </div>
            </div>
          ))}
        </>
      )}
    </div>
  );
}
