export type BadgeTone = 'emerald' | 'rose' | 'amber' | 'sky' | 'violet' | 'indigo' | 'slate';

export interface StatusMeta {
  label: string;
  tone: BadgeTone;
}

const STATUS_MAP: Record<string, StatusMeta> = {
  // Confirmation & Visit statuses
  confirmed: { label: 'Confirmed', tone: 'emerald' },
  cancelled: { label: 'Cancelled', tone: 'rose' },
  rescheduled: { label: 'Rescheduled', tone: 'sky' },
  reschedule_requested: { label: 'Reschedule Req.', tone: 'sky' },
  allocated_from_waitlist: { label: 'Waitlist Allocated', tone: 'sky' },
  scheduled: { label: 'Scheduled', tone: 'slate' },
  unconfirmed: { label: 'Unconfirmed', tone: 'amber' },
  pending: { label: 'Pending', tone: 'amber' },
  pending_followup: { label: 'Pending Follow-up', tone: 'amber' },
  no_answer: { label: 'No Answer', tone: 'amber' },
  human_review: { label: 'Human Review', tone: 'amber' },
  safety_escalated: { label: 'Safety Escalated', tone: 'rose' },
  dnc_paused: { label: 'DNC Paused', tone: 'violet' },
  do_not_call: { label: 'Do Not Call', tone: 'violet' },

  // Slot statuses
  available: { label: 'Available', tone: 'emerald' },
  released: { label: 'Released', tone: 'emerald' },
  booked: { label: 'Booked', tone: 'indigo' },
  occupied: { label: 'Occupied', tone: 'indigo' },
  held: { label: 'Held', tone: 'amber' },

  // Waiting list
  waiting: { label: 'Waiting', tone: 'slate' },
  offered: { label: 'Offer Sent', tone: 'sky' },
  accepted: { label: 'Accepted', tone: 'emerald' },
  allocated: { label: 'Allocated', tone: 'emerald' },
  declined: { label: 'Declined', tone: 'rose' },
  expired: { label: 'Expired', tone: 'slate' },

  // Call session status
  active: { label: 'Active Call', tone: 'emerald' },
  awaiting_input: { label: 'Awaiting Input', tone: 'sky' },
  interrupted_human_review: { label: 'Paused · Human Review', tone: 'amber' },
  completed: { label: 'Completed', tone: 'emerald' },
  ended: { label: 'Ended', tone: 'slate' },
  error: { label: 'Error', tone: 'rose' },

  // Human review cases
  open: { label: 'Open', tone: 'amber' },
  resolved: { label: 'Resolved', tone: 'emerald' },
  approved: { label: 'Approved', tone: 'emerald' },
  rejected: { label: 'Rejected', tone: 'rose' },

  // Urgency
  low: { label: 'Low', tone: 'slate' },
  normal: { label: 'Normal', tone: 'slate' },
  high: { label: 'High', tone: 'amber' },
  critical: { label: 'Critical', tone: 'rose' },

  // RAG grounding
  grounded: { label: 'Grounded', tone: 'emerald' },
  partial_fee_only_unknown_repair_cost: { label: 'Partial · Fee Only', tone: 'amber' },
  unsupported: { label: 'Unsupported', tone: 'rose' },

  // Node execution
  started: { label: 'Running', tone: 'indigo' },
  interrupted: { label: 'Interrupted', tone: 'amber' },
  skipped: { label: 'Skipped', tone: 'slate' },

  // Tests
  pass: { label: 'Pass', tone: 'emerald' },
  passed: { label: 'Pass', tone: 'emerald' },
  fail: { label: 'Fail', tone: 'rose' },
  failed: { label: 'Fail', tone: 'rose' },
  not_run: { label: 'Not Run', tone: 'slate' },

  // Health
  healthy: { label: 'Healthy', tone: 'emerald' },
  ok: { label: 'OK', tone: 'emerald' },
  connected: { label: 'Connected', tone: 'emerald' },
  degraded: { label: 'Degraded', tone: 'amber' },
  offline: { label: 'Offline', tone: 'rose' },
  unavailable: { label: 'Unavailable', tone: 'rose' },
};

export function getStatusMeta(status: string | null | undefined): StatusMeta {
  if (!status) return { label: 'Unknown', tone: 'slate' };
  const key = status.toLowerCase().trim();
  if (STATUS_MAP[key]) return STATUS_MAP[key];
  return {
    label: status
      .replace(/_/g, ' ')
      .replace(/\b\w/g, (c) => c.toUpperCase()),
    tone: 'slate',
  };
}

export const BADGE_TONE_CLASSES: Record<BadgeTone, string> = {
  emerald: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  rose: 'bg-rose-50 text-rose-700 border-rose-200',
  amber: 'bg-amber-50 text-amber-800 border-amber-200',
  sky: 'bg-sky-50 text-sky-700 border-sky-200',
  violet: 'bg-violet-50 text-violet-700 border-violet-200',
  indigo: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  slate: 'bg-slate-100 text-slate-700 border-slate-200',
};
