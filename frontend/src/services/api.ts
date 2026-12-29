import type {
  AlternativeSlot,
  CallSessionResponse,
  CampaignResult,
  CustomerRecord,
  DashboardMetrics,
  GraphTopologyResponse,
  HealthResponse,
  HumanReviewCase,
  LanguageCode,
  LogEntry,
  MongoDemoResponse,
  RAGDocument,
  RAGQueryResult,
  ScheduleResponse,
  ScheduleSlot,
  SqlDemoResponse,
  TechnicianRecord,
  TestCaseMeta,
  TestCaseRunResult,
  VisitRecord,
  WaitingListEntry,
} from '@/types/api';
import { extractArray } from '@/lib/utils';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/$/, '');

export class ApiError extends Error {
  status: number;
  code?: string;
  detail: string;
  alternatives: AlternativeSlot[];
  raw: unknown;

  constructor(
    status: number,
    detail: string,
    options?: { code?: string; alternatives?: AlternativeSlot[]; raw?: unknown }
  ) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.code = options?.code;
    this.alternatives = options?.alternatives ?? [];
    this.raw = options?.raw;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
  const headers: HeadersInit = {
    Accept: 'application/json',
    ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
    ...init?.headers,
  };

  let res: Response;
  try {
    res = await fetch(url, { ...init, headers });
  } catch (err) {
    const msg = err instanceof Error ? err.message : 'Network error';
    throw new ApiError(0, `Cannot reach backend API (${url}). ${msg}`, { code: 'NETWORK_ERROR', raw: err });
  }

  const contentType = res.headers.get('content-type') || '';
  const isJson = contentType.includes('application/json');
  const body = isJson ? await res.json().catch(() => null) : await res.text().catch(() => '');

  if (!res.ok) {
    let detail = `Request failed with status ${res.status}`;
    let code: string | undefined;
    let alternatives: AlternativeSlot[] = [];

    if (body && typeof body === 'object') {
      const rec = body as Record<string, unknown>;
      if (typeof rec.detail === 'string') {
        detail = rec.detail;
      } else if (typeof rec.error === 'string') {
        detail = rec.error;
      } else if (typeof rec.message === 'string') {
        detail = rec.message;
      } else if (rec.detail && typeof rec.detail === 'object') {
        const d = rec.detail as Record<string, unknown>;
        detail = (typeof d.detail === 'string' && d.detail) || (typeof d.message === 'string' && d.message) || JSON.stringify(d);
        if (Array.isArray(d.alternatives)) {
          alternatives = d.alternatives as AlternativeSlot[];
        }
      }
      if (typeof rec.code === 'string') code = rec.code;
      if (Array.isArray(rec.alternatives)) alternatives = rec.alternatives as AlternativeSlot[];
    } else if (typeof body === 'string' && body.trim()) {
      detail = body.slice(0, 300);
    }

    throw new ApiError(res.status, detail, { code, alternatives, raw: body });
  }

  return body as T;
}

export const api = {
  // Health & Dashboard
  getHealth: (signal?: AbortSignal) => request<HealthResponse>('/health', { signal }),

  getDashboardMetrics: (signal?: AbortSignal) =>
    request<DashboardMetrics>('/dashboard/metrics', { signal }),

  runCampaign: (payload: {
    scenario: 'realistic_mix' | 'confirm_all_eligible' | 'dry_run';
    include_previously_unconfirmed?: boolean;
  }) =>
    request<CampaignResult>('/campaigns/confirm-tomorrow', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  resetDemoData: () =>
    request<Record<string, unknown>>('/demo/reset', {
      method: 'POST',
      body: JSON.stringify({ confirm: 'RESET_DEMO_DATA' }),
    }),

  // Entities
  getCustomers: async (signal?: AbortSignal): Promise<CustomerRecord[]> => {
    const res = await request<unknown>('/customers', { signal });
    return extractArray<CustomerRecord>(res, ['customers', 'items', 'data']);
  },

  getCustomer: (customerId: string, signal?: AbortSignal) =>
    request<CustomerRecord>(`/customers/${encodeURIComponent(customerId)}`, { signal }),

  getTechnicians: async (signal?: AbortSignal): Promise<TechnicianRecord[]> => {
    const res = await request<unknown>('/technicians', { signal });
    return extractArray<TechnicianRecord>(res, ['technicians', 'items', 'data']);
  },

  getVisits: async (signal?: AbortSignal): Promise<VisitRecord[]> => {
    const res = await request<unknown>('/visits', { signal });
    return extractArray<VisitRecord>(res, ['visits', 'items', 'data']);
  },

  getVisit: (visitId: string, signal?: AbortSignal) =>
    request<VisitRecord>(`/visits/${encodeURIComponent(visitId)}`, { signal }),

  // Call Simulator
  startCallSession: (payload: {
    visit_id: string;
    language: LanguageCode;
    is_test_fixture?: boolean;
  }) =>
    request<CallSessionResponse>('/calls/sessions', {
      method: 'POST',
      body: JSON.stringify({ is_test_fixture: false, ...payload }),
    }),

  getCallSession: (sessionId: string, signal?: AbortSignal) =>
    request<CallSessionResponse>(`/calls/sessions/${encodeURIComponent(sessionId)}`, { signal }),

  sendCallInput: (
    sessionId: string,
    payload: {
      channel: 'dtmf' | 'text' | 'speech';
      value: string;
      language?: LanguageCode;
      idempotency_key?: string;
    }
  ) =>
    request<CallSessionResponse>(`/calls/sessions/${encodeURIComponent(sessionId)}/input`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  simulateNoAnswer: (sessionId: string) =>
    request<CallSessionResponse>(`/calls/sessions/${encodeURIComponent(sessionId)}/no-answer`, {
      method: 'POST',
    }),

  endCallSession: (sessionId: string) =>
    request<CallSessionResponse>(`/calls/sessions/${encodeURIComponent(sessionId)}/end`, {
      method: 'POST',
    }),

  getCallStreamUrl: (sessionId: string) =>
    `${API_BASE}/calls/sessions/${encodeURIComponent(sessionId)}/stream`,

  // Schedule
  getSchedule: (date?: string, signal?: AbortSignal) => {
    const qs = date ? `?date=${encodeURIComponent(date)}` : '';
    return request<ScheduleResponse>(`/schedule${qs}`, { signal });
  },

  getScheduleSlots: async (date?: string, signal?: AbortSignal): Promise<ScheduleSlot[]> => {
    const qs = date ? `?date=${encodeURIComponent(date)}` : '';
    const res = await request<unknown>(`/schedule/slots${qs}`, { signal });
    return extractArray<ScheduleSlot>(res, ['slots', 'items', 'data']);
  },

  assignSchedule: (payload: {
    visit_id?: string | null;
    waiting_list_id?: string | null;
    technician_slot_id: number;
    reason?: string;
    idempotency_key?: string;
  }) =>
    request<Record<string, unknown>>('/schedule/assign', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Waiting List
  getWaitingList: async (signal?: AbortSignal): Promise<WaitingListEntry[]> => {
    const res = await request<unknown>('/waiting-list', { signal });
    return extractArray<WaitingListEntry>(res, ['waiting_list', 'entries', 'items', 'data']);
  },

  offerWaitlistSlot: (
    waitingListId: string,
    payload: { technician_slot_id: number; reason?: string }
  ) =>
    request<Record<string, unknown>>(`/waiting-list/${encodeURIComponent(waitingListId)}/offer`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  respondWaitlistOffer: (
    waitingListId: string,
    payload: { accepted: boolean; response_note?: string; idempotency_key?: string }
  ) =>
    request<Record<string, unknown>>(`/waiting-list/${encodeURIComponent(waitingListId)}/respond`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Human Review
  getHumanReviews: async (status?: string, signal?: AbortSignal): Promise<HumanReviewCase[]> => {
    const qs = status && status !== 'all' ? `?status=${encodeURIComponent(status)}` : '';
    const res = await request<unknown>(`/human-review${qs}`, { signal });
    return extractArray<HumanReviewCase>(res, ['cases', 'items', 'reviews', 'data']);
  },

  getHumanReviewCase: (caseId: string, signal?: AbortSignal) =>
    request<HumanReviewCase>(`/human-review/${encodeURIComponent(caseId)}`, { signal }),

  resolveHumanReview: (
    caseId: string,
    payload: {
      action: 'approve' | 'reject' | 'confirm' | 'cancel' | 'reschedule' | 'resolve';
      preferred_slot?: string;
      technician_slot_id?: number;
      notes?: string;
      override_fields?: Record<string, unknown>;
      resolved_by?: string;
      idempotency_key?: string;
    }
  ) =>
    request<Record<string, unknown>>(`/human-review/${encodeURIComponent(caseId)}/resolve`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // RAG & Knowledge Base
  getRagDocuments: async (signal?: AbortSignal): Promise<RAGDocument[]> => {
    const res = await request<unknown>('/rag/documents', { signal });
    return extractArray<RAGDocument>(res, ['documents', 'items', 'data']);
  },

  queryRag: (payload: { query: string; language?: LanguageCode; top_k?: number }) =>
    request<RAGQueryResult>('/rag/query', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Graph Topology
  getGraphTopology: (signal?: AbortSignal) =>
    request<GraphTopologyResponse>('/graph/topology', { signal }),

  // Logs & Observability
  getLogs: async (
    kind: 'calls' | 'transcripts' | 'extractions' | 'decisions' | 'errors',
    signal?: AbortSignal
  ): Promise<LogEntry[]> => {
    const res = await request<unknown>(`/logs/${kind}`, { signal });
    return extractArray<LogEntry>(res, [kind, 'logs', 'items', 'entries', 'documents', 'data']);
  },

  getSqlDemo: (signal?: AbortSignal) => request<SqlDemoResponse>('/logs/sql-demo', { signal }),

  getMongoDemo: (signal?: AbortSignal) => request<MongoDemoResponse>('/logs/mongo-demo', { signal }),

  // Test Lab
  getTestCases: async (signal?: AbortSignal): Promise<TestCaseMeta[]> => {
    const res = await request<unknown>('/test-lab/cases', { signal });
    return extractArray<TestCaseMeta>(res, ['cases', 'tests', 'items', 'data']);
  },

  runTestCase: (caseId: string) =>
    request<TestCaseRunResult>(`/test-lab/run/${encodeURIComponent(caseId)}`, {
      method: 'POST',
    }),

  runAllTests: () =>
    request<Record<string, unknown>>('/test-lab/run-all', {
      method: 'POST',
    }),
};
