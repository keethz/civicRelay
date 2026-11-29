export interface Report {
  id: number;
  description: string;
  photo_path: string | null;
  latitude: number;
  longitude: number;
  category: string | null;
  agency: string | null;
  status: string;
  urgency: string | null;
  ai_reason: string | null;
  ai_confidence: number | null;
  is_emergency: boolean;
  held_for_review: boolean;
  supporter_count: number;
  canonical_id: number | null;
  after_check_passed: boolean | null;
  after_check_reason: string | null;
  policy_ref?: string | null;        // city policy section the routing is grounded in
  policy_sla_hours?: number | null;  // response target from that policy
  created_at: string | null;
}

export interface WorkOrder {
  id: number;
  report_id: number;
  agency: string;
  status: string;
  notes: string | null;
  created_at: string | null;
}

export interface AreaAlert {
  id: number;
  subscriber_token: string;
  latitude: number;
  longitude: number;
  radius_meters: number;
  created_at: string | null;
}

export interface AlertNotification {
  id: number;
  report_id: number;
  seen: boolean;
  created_at: string | null;
}

export const AGENCY_LABELS: Record<string, string> = {
  waste_disposal: 'Waste Disposal',
  public_works: 'Public Works',
  electric_utility: 'Electric Utility',
  police: 'Police (Non-Emergency)',
  dispatcher: 'Human Dispatcher',
};

export const STATUS_LABELS: Record<string, string> = {
  new: 'New',
  pending_review: 'Pending Review',
  accepted: 'Accepted',
  in_progress: 'In Progress',
  resolved: 'Resolved',
  disputed: 'Disputed',
  duplicate: 'Duplicate',
};

export const CATEGORY_LABELS: Record<string, string> = {
  waste: 'Waste / Dumping',
  roads: 'Roads / Sidewalks',
  power: 'Power / Utilities',
  safety: 'Safety',
  unsure: 'Unsure',
};

export const URGENCY_COLORS: Record<string, string> = {
  low: '#6b7280',
  medium: '#f59e0b',
  high: '#ef4444',
  emergency: '#dc2626',
};
