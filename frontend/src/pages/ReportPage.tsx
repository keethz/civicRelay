import { useEffect, useRef, useState } from 'react';
import { MapContainer, TileLayer, Marker, useMapEvents } from 'react-leaflet';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { createReport, getReport } from '../api';
import type { Report } from '../types';
import { CATEGORY_LABELS, AGENCY_LABELS } from '../types';

delete (L.Icon.Default.prototype as any)._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png',
  iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png',
  shadowUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png',
});

// Emergency keywords to trigger the call-911 overlay
const EMERGENCY_RE = /\b(fire|flame|burning|downed.?line|gas.?leak|explosion|gunshot|shooting|assault|attack|911|emergency)\b/i;

// ── Triage result poller ───────────────────────────────────────────────────────
// Polls GET /reports/:id every 2s until category is set, then reveals AI result.
function TriageResultPoller({ initial, onReset }: { initial: Report; onReset: () => void }) {
  const [report, setReport] = useState<Report>(initial);
  const [triaged, setTriaged] = useState(!!initial.category);

  useEffect(() => {
    if (triaged) return;
    const id = setInterval(async () => {
      try {
        const updated = await getReport(initial.id);
        setReport(updated);
        if (updated.category) {
          setTriaged(true);
          clearInterval(id);
        }
      } catch {
        clearInterval(id);
      }
    }, 2000);
    return () => clearInterval(id);
  }, [initial.id, triaged]);

  return (
    <div className="card" style={{ maxWidth: 520, margin: '2rem auto' }}>
      <div style={{ fontSize: '2.5rem', textAlign: 'center', marginBottom: '0.5rem' }}>✅</div>
      <h2 style={{ textAlign: 'center', margin: '0 0 0.75rem' }}>Report Submitted</h2>
      <p className="muted" style={{ textAlign: 'center' }}>Report #{report.id} received.</p>

      {!triaged ? (
        <div style={{ textAlign: 'center', margin: '1rem 0', color: '#57606a' }}>
          <span className="spinner" /> AI is triaging your report…
        </div>
      ) : (
        <div style={{ margin: '1rem 0', background: '#f7f8fa', borderRadius: 8, padding: '0.85rem 1rem' }}>
          <div style={{ fontWeight: 600, marginBottom: 4 }}>AI Triage Result</div>
          {report.category && (
            <div>Category: <strong>{CATEGORY_LABELS[report.category] ?? report.category}</strong></div>
          )}
          {report.urgency && (
            <div>Urgency: <strong style={{ textTransform: 'capitalize' }}>{report.urgency}</strong></div>
          )}
          {report.agency && (
            <div>Routed to: <strong>{AGENCY_LABELS[report.agency] ?? report.agency}</strong></div>
          )}
          {report.ai_confidence !== null && report.ai_confidence !== undefined && (
            <div>Confidence: <strong>{Math.round(report.ai_confidence * 100)}%</strong></div>
          )}
          {report.policy_ref && (
            <p className="muted" style={{ margin: '6px 0 0' }}>📘 City policy: {report.policy_ref}</p>
          )}
          {report.ai_reason && (
            <p className="muted" style={{ margin: '6px 0 0' }}>{report.ai_reason}</p>
          )}
          {report.held_for_review && (
            <p style={{ margin: '8px 0 0', color: '#b45309', fontSize: '0.88rem' }}>
              ⚠ Held for human review before being published on the map.
            </p>
          )}
        </div>
      )}

      <div style={{ textAlign: 'center', marginTop: '1rem' }}>
        <button className="btn btn-primary" onClick={onReset}>Submit another</button>
      </div>
    </div>
  );
}

function PinDropper({ onPin }: { onPin: (lat: number, lng: number) => void }) {
  useMapEvents({ click: (e) => onPin(e.latlng.lat, e.latlng.lng) });
  return null;
}

export default function ReportPage() {
  const [description, setDescription] = useState('');
  const [lat, setLat] = useState<number | null>(null);
  const [lng, setLng] = useState<number | null>(null);
  const [photo, setPhoto] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState<Report | null>(null);
  const [error, setError] = useState('');
  const [showEmergency, setShowEmergency] = useState(false);
  const [locating, setLocating] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const handleDescriptionChange = (val: string) => {
    setDescription(val);
    if (EMERGENCY_RE.test(val)) setShowEmergency(true);
  };

  const handlePhoto = (file: File | null) => {
    setPhoto(file);
    if (file) {
      const reader = new FileReader();
      reader.onload = (e) => setPreview(e.target?.result as string);
      reader.readAsDataURL(file);
    } else {
      setPreview(null);
    }
  };

  const useMyLocation = () => {
    if (!navigator.geolocation) { alert('Geolocation not supported.'); return; }
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => { setLat(pos.coords.latitude); setLng(pos.coords.longitude); setLocating(false); },
      () => { alert('Could not get location. Drop a pin instead.'); setLocating(false); }
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (lat === null || lng === null) { setError('Please set your location (use my location or drop a pin).'); return; }
    setError('');
    setSubmitting(true);
    try {
      const fd = new FormData();
      fd.append('description', description);
      fd.append('latitude', String(lat));
      fd.append('longitude', String(lng));
      fd.append('photo', photo!);
      const result = await createReport(fd);
      setSubmitted(result);
      setDescription('');
      setLat(null); setLng(null);
      setPhoto(null); setPreview(null);
    } catch (err: any) {
      setError(err?.response?.data?.detail ?? 'Failed to submit report. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  if (showEmergency) {
    return (
      <div className="emergency-overlay">
        <h1>⚠️ Emergency Detected</h1>
        <div className="phone">📞 911</div>
        <p>Your description contains emergency keywords. Please call 911 immediately if there is a danger to life or safety.</p>
        <p style={{ fontSize: '0.95rem', opacity: 0.85 }}>After calling 911, you can still submit this report to CivicRelay for follow-up.</p>
        <div style={{ display: 'flex', gap: '1rem' }}>
          <button className="btn btn-secondary" onClick={() => setShowEmergency(false)}>
            Continue filing report
          </button>
          <a href="tel:911" className="btn btn-danger">Call 911 now</a>
        </div>
      </div>
    );
  }

  if (submitted) {
    return <TriageResultPoller initial={submitted} onReset={() => setSubmitted(null)} />;
  }

  return (
    <div style={{ maxWidth: 600, margin: '0 auto' }}>
      <h2>Report a Civic Issue</h2>
      <p className="muted">Take or upload a photo, describe the problem, and confirm your location. AI will route it to the right agency automatically.</p>

      <form onSubmit={handleSubmit}>
        {/* Photo */}
        <div className="form-group">
          <label>Photo <span style={{ color: '#ef4444' }}>*</span></label>
          <input
            ref={fileRef}
            type="file"
            accept="image/*"
            capture="environment"
            required
            onChange={(e) => handlePhoto(e.target.files?.[0] ?? null)}
          />
          {preview && <img src={preview} alt="preview" className="photo-preview" />}
        </div>

        {/* Description */}
        <div className="form-group">
          <label>Description *</label>
          <textarea
            value={description}
            onChange={(e) => handleDescriptionChange(e.target.value)}
            placeholder="Describe the issue (e.g. large pothole on Oak St near bus stop)"
            required
            minLength={5}
          />
        </div>

        {/* Location */}
        <div className="form-group">
          <label>Location *</label>
          <button type="button" className="btn btn-secondary btn-sm" onClick={useMyLocation} disabled={locating} style={{ width: 'fit-content' }}>
            {locating ? <><span className="spinner" /> Locating…</> : '📍 Use my location'}
          </button>
          {lat !== null && <p className="muted" style={{ margin: '4px 0' }}>📌 {lat.toFixed(5)}, {lng!.toFixed(5)} — or drop a new pin below</p>}
        </div>

        <div className="map-container" style={{ height: 300, marginBottom: '1rem' }}>
          <MapContainer center={lat !== null ? [lat, lng!] : [40.7128, -74.006]} zoom={lat !== null ? 15 : 12} style={{ width: '100%', height: '100%' }}>
            <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
            <PinDropper onPin={(la, ln) => { setLat(la); setLng(ln); }} />
            {lat !== null && <Marker position={[lat, lng!]} />}
          </MapContainer>
        </div>

        {error && <div className="error-msg" style={{ marginBottom: '0.75rem' }}>{error}</div>}

        <button className="btn btn-primary" type="submit" disabled={submitting || !description.trim() || !photo}>
          {submitting ? <><span className="spinner" /> Submitting…</> : '🚀 Submit Report'}
        </button>
      </form>
    </div>
  );
}
