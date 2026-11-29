import axios from 'axios';
import type { Report, WorkOrder, AreaAlert, AlertNotification } from './types';

const api = axios.create({ baseURL: '' });

// ── Auth ───────────────────────────────────────────────────────────────────

export interface AuthSession {
  token: string;
  username: string;
  role: 'agency_staff' | 'dispatcher' | 'admin';
  agency: string | null;
}

const AUTH_KEY = 'civic_auth';

export function getSession(): AuthSession | null {
  try { return JSON.parse(localStorage.getItem(AUTH_KEY) ?? 'null'); } catch { return null; }
}

export function logout(): void {
  localStorage.removeItem(AUTH_KEY);
}

export async function login(username: string, password: string): Promise<AuthSession> {
  const body = new URLSearchParams({ username, password });
  const { data } = await api.post('/auth/token', body);
  const session: AuthSession = { token: data.access_token, username, role: data.role, agency: data.agency };
  localStorage.setItem(AUTH_KEY, JSON.stringify(session));
  return session;
}

api.interceptors.request.use((config) => {
  const s = getSession();
  if (s) config.headers.Authorization = `Bearer ${s.token}`;
  return config;
});

api.interceptors.response.use(undefined, (err) => {
  // Expired/invalid token: drop it so the dashboard shows the sign-in screen again.
  if (err.response?.status === 401 && getSession()) {
    logout();
    window.dispatchEvent(new Event('civic-auth-expired'));
  }
  return Promise.reject(err);
});

// ── Reports ────────────────────────────────────────────────────────────────

export async function getReports(params?: { status?: string; agency?: string }): Promise<Report[]> {
  const { data } = await api.get('/reports', { params: { limit: 200, ...params } });
  return Array.isArray(data) ? data : data.items;
}

export async function getReport(id: number): Promise<Report> {
  const { data } = await api.get(`/reports/${id}`);
  return data;
}

export async function createReport(formData: FormData): Promise<Report> {
  const { data } = await api.post('/reports', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

export async function reviewReport(id: number, approve: boolean): Promise<void> {
  await api.post(`/reports/${id}/review`, null, { params: { approve } });
}

export async function uploadAfterPhoto(id: number, photo: File): Promise<{ passed: boolean; reason: string }> {
  const fd = new FormData();
  fd.append('photo', photo);
  const { data } = await api.post(`/reports/${id}/after-photo`, fd, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

export async function disputeResolution(id: number, reason: string): Promise<void> {
  await api.post(`/reports/${id}/dispute`, { reason });
}

export async function supportReport(id: number, token: string): Promise<{ supporter_count: number }> {
  const { data } = await api.post(`/reports/${id}/support`, null, { params: { token } });
  return data;
}

// ── Work orders ────────────────────────────────────────────────────────────

export async function getWorkOrders(params?: { agency?: string; status?: string }): Promise<WorkOrder[]> {
  const { data } = await api.get('/work-orders', { params });
  return data;
}

export async function updateWorkOrder(id: number, status: string, notes?: string): Promise<WorkOrder> {
  const { data } = await api.patch(`/work-orders/${id}`, { status, notes });
  return data;
}

// ── Alerts ─────────────────────────────────────────────────────────────────

export async function subscribeAlerts(lat: number, lng: number, radius: number): Promise<AreaAlert> {
  const { data } = await api.post('/alerts/subscribe', {
    latitude: lat,
    longitude: lng,
    radius_meters: radius,
  });
  return data;
}

export async function getAlerts(token: string): Promise<AlertNotification[]> {
  const { data } = await api.get(`/alerts/${token}`);
  return data;
}

export async function markAlertSeen(token: string, notifId: number): Promise<void> {
  await api.post(`/alerts/${token}/${notifId}/seen`);
}
