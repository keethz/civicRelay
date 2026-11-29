import { useState, useEffect } from 'react';
import axios from 'axios';

interface VerificationSummary {
  report_id: number;
  total: number;
  fixed: number;
  still_problem: number;
  partially_fixed: number;
  wrong_location: number;
  unsafe_to_verify: number;
  community_verdict: string;
  reopened: boolean;
}

const VERDICTS = [
  { key: 'fixed',            emoji: '✅', label: 'Fixed',            color: '#22c55e' },
  { key: 'still_problem',    emoji: '❌', label: 'Still a problem',  color: '#ef4444' },
  { key: 'partially_fixed',  emoji: '🔧', label: 'Partially fixed',  color: '#f59e0b' },
  { key: 'wrong_location',   emoji: '📍', label: 'Wrong location',   color: '#8b5cf6' },
  { key: 'unsafe_to_verify', emoji: '⚠️', label: "Unsafe to verify", color: '#6b7280' },
];

const VERDICT_LABELS: Record<string, string> = {
  confirmed_fixed:   '✅ Community confirms: Fixed',
  needs_attention:   '⚠ Community says: Needs attention',
  insufficient_data: '🕐 Waiting for more verifications (need 3+)',
};

export default function CommunityVerify({ reportId }: { reportId: number }) {
  const [summary, setSummary] = useState<VerificationSummary | null>(null);
  const [selected, setSelected] = useState('');
  const [comment, setComment] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState('');

  const myToken = (() => {
    let t = localStorage.getItem('civic_token');
    if (!t) { t = crypto.randomUUID(); localStorage.setItem('civic_token', t); }
    return t;
  })();

  const hasVoted = !!localStorage.getItem(`verified_${reportId}`);

  useEffect(() => {
    axios.get(`/reports/${reportId}/verify`)
      .then(r => setSummary(r.data))
      .catch(() => {});
  }, [reportId, submitted]);

  const submit = async () => {
    if (!selected) return;
    setSubmitting(true);
    setError('');
    try {
      const { data } = await axios.post(`/reports/${reportId}/verify`, {
        verdict: selected,
        token: myToken,
        comment: comment || undefined,
      });
      setSummary(data);
      setSubmitted(true);
      localStorage.setItem(`verified_${reportId}`, '1');
      if (data.reopened) {
        alert('⚠ Community has re-opened this report — the issue was not fixed.');
      }
    } catch (e: any) {
      setError(e?.response?.data?.detail ?? 'Could not submit verification.');
    } finally {
      setSubmitting(false);
    }
  };

  const total = summary?.total ?? 0;

  return (
    <div style={{ marginTop: '1rem', background: '#f7f8fa', borderRadius: 8, padding: '0.85rem 1rem', border: '1px solid #e5e7eb' }}>
      <div style={{ fontWeight: 600, fontSize: '0.9rem', marginBottom: '0.5rem' }}>
        🏘 Community Verification
        {total > 0 && <span className="muted" style={{ fontWeight: 400, marginLeft: 8 }}>{total} vote{total > 1 ? 's' : ''}</span>}
      </div>

      {/* Verdict summary bar */}
      {total > 0 && summary && (
        <div style={{ marginBottom: '0.6rem' }}>
          <div style={{ display: 'flex', height: 8, borderRadius: 4, overflow: 'hidden', marginBottom: 4 }}>
            {VERDICTS.map(v => {
              const count = summary[v.key as keyof VerificationSummary] as number;
              const pct = total > 0 ? (count / total) * 100 : 0;
              return pct > 0 ? (
                <div key={v.key} style={{ width: `${pct}%`, background: v.color }} title={`${v.label}: ${count}`} />
              ) : null;
            })}
          </div>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', fontSize: '0.78rem' }}>
            {VERDICTS.map(v => {
              const count = summary[v.key as keyof VerificationSummary] as number;
              return count > 0 ? (
                <span key={v.key} style={{ color: v.color }}>{v.emoji} {v.label}: {count}</span>
              ) : null;
            })}
          </div>
          {summary.community_verdict && (
            <div style={{ marginTop: 6, fontSize: '0.82rem', fontWeight: 600, color: summary.community_verdict === 'confirmed_fixed' ? '#22c55e' : summary.community_verdict === 'needs_attention' ? '#ef4444' : '#6b7280' }}>
              {VERDICT_LABELS[summary.community_verdict]}
            </div>
          )}
        </div>
      )}

      {/* Voting form */}
      {!hasVoted && !submitted ? (
        <>
          <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
            {VERDICTS.map(v => (
              <button
                key={v.key}
                onClick={() => setSelected(v.key)}
                style={{
                  padding: '5px 10px', borderRadius: 6, fontSize: '0.8rem', cursor: 'pointer',
                  border: `2px solid ${selected === v.key ? v.color : '#e5e7eb'}`,
                  background: selected === v.key ? v.color + '22' : '#fff',
                  fontWeight: selected === v.key ? 700 : 400,
                  color: selected === v.key ? v.color : '#57606a',
                  transition: 'all 0.15s',
                }}
              >
                {v.emoji} {v.label}
              </button>
            ))}
          </div>
          <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'flex-start' }}>
            <input
              type="text"
              placeholder="Optional comment…"
              value={comment}
              onChange={e => setComment(e.target.value)}
              style={{ flex: 1, border: '1px solid #e5e7eb', borderRadius: 6, padding: '4px 8px', fontSize: '0.82rem' }}
            />
            <button
              className="btn btn-primary btn-sm"
              onClick={submit}
              disabled={!selected || submitting}
            >
              {submitting ? <span className="spinner" /> : 'Submit'}
            </button>
          </div>
          {error && <div className="error-msg" style={{ marginTop: 6, fontSize: '0.8rem' }}>{error}</div>}
        </>
      ) : (
        <p style={{ margin: 0, fontSize: '0.82rem', color: '#57606a' }}>
          {hasVoted || submitted ? '✓ You have already verified this report.' : ''}
        </p>
      )}
    </div>
  );
}
