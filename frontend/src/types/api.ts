export type IntentType =
  | 'confirm'
  | 'cancel'
  | 'reschedule'
  | 'ask_question'
  | 'safety_emergency'
  | 'do_not_call'
  | 'ambiguous'
  | 'unknown';

export type ConfirmationStatus =
  | 'scheduled'
  | 'confirmed'
  | 'cancelled'
  | 'rescheduled'
  | 'reschedule_requested'
  | 'unconfirmed'
  | 'pending_followup'
  | 'human_review'
  | 'safety_escalated'
  | 'dnc_paused';

export type UrgencyLevel = 'low' | 'normal' | 'high' | 'critical';
export type LanguageCode = 'en' | 'hi' | 'hinglish';
export type ChannelType = 'dtmf' | 'text' | 'speech' | 'system' | 'no_answer';

export interface ServiceStatus {
  status?: string;
  connected?: boolean;
  ok?: boolean;
  healthy?: boolean;
  detail?: string;
  latency_ms?: number;
  collection_name?: string;
  indexed_documents?: number;
  embedding_backend?: string;
  embedding_model?: string;
  fallback_active?: boolean;
  fallback_reason?: string | null;
  [key: string]: unknown;
}

export interface HealthResponse {
  status: string;
  postgres?: ServiceStatus | string | boolean;
  mongodb?: ServiceStatus | string | boolean;
  chromadb?: ServiceStatus | string | boolean;
  llm_mode?: 'gemini' | 'mock' | string;
  gemini_model?: string;
  langsmith?: ServiceStatus | string | boolean;
  langsmith_enabled?: boolean;
  langsmith_project?: string;
  tomorrow_date?: string;
  timezone?: string;
  services?: Record<string, ServiceStatus | string | boolean>;
  [key: string]: unknown;
}

export interface TechnicianUtilizationItem {
  technician_id: string;
  technician_name: string;
  booked?: number;
  booked_slots?: number;
  confirmed?: number;
  available?: number;
  available_slots?: number;
  total?: number;
  total_slots?: number;
  utilization_pct?: number;
}

export interface CallOutcomeItem {
  outcome?: string;
  name?: string;
  label?: string;
  count: number;
}

export interface ActivityEvent {
  id?: string | number;
  event_type?: string;
  action?: string;
  summary?: string;
  message?: string;
  decision_reason?: string;
  visit_id?: string | null;
  customer_id?: string | null;
  customer_name?: string | null;
  node_name?: string | null;
  status?: string | null;
  trace_id?: string | null;
  trace_url?: string | null;
  timestamp?: string;
  created_at?: string;
}

export interface DashboardMetrics {
  tomorrow_date?: string;
  timezone?: string;
  total_scheduled: number;
  confirmed: number;
  cancelled: number;
  pending: number;
  rescheduled?: number;
  available_slots: number;
  waiting_list: number;
  human_review: number;
  do_not_call: number;
  total_slots?: number;
  technician_utilization: TechnicianUtilizationItem[];
  call_outcomes: CallOutcomeItem[];
  recent_activity: ActivityEvent[];
  llm_mode?: string;
  [key: string]: unknown;
}

export interface CustomerRecord {
  customer_id: string;
  name: string;
  phone?: string;
  address?: string;
  landmark?: string | null;
  preferred_language?: LanguageCode | string;
  language?: LanguageCode | string;
  do_not_call: boolean;
  dnc_reason?: string | null;
  notes?: string | null;
  created_at?: string;
}

export interface TechnicianRecord {
  technician_id: string;
  name: string;
  skills: string[];
  zone?: string;
  phone?: string;
  active?: boolean;
}

export interface VisitRecord {
  visit_id: string;
  customer_id: string;
  customer_name?: string;
  phone?: string;
  customer_phone?: string;
  address?: string;
  landmark?: string | null;
  appliance_type: string;
  appliance_problem?: string | null;
  scheduled_date?: string;
  scheduled_slot?: string | null;
  time_slot?: string | null;
  technician_id?: string | null;
  technician_name?: string | null;
  technician_slot_id?: number | null;
  language?: LanguageCode | string;
  confirmation_status: string;
  call_outcome?: string | null;
  urgency?: UrgencyLevel | string;
  do_not_call?: boolean;
  retry_count?: number;
  decision_reason?: string | null;
  notes?: string | null;
  created_at?: string;
  updated_at?: string;
  customer?: CustomerRecord;
  technician?: TechnicianRecord;
  transcripts?: Record<string, unknown>[];
  call_attempts?: Record<string, unknown>[];
  attempts?: Record<string, unknown>[];
  extractions?: Record<string, unknown>[];
}

export interface DetailExtraction {
  customer_id?: string | null;
  visit_id?: string | null;
  intent: IntentType | string;
  confirmation_status: ConfirmationStatus | string;
  appliance_type?: string | null;
  appliance_problem?: string | null;
  landmark?: string | null;
  preferred_date?: string | null;
  preferred_time_slot?: string | null;
  urgency: UrgencyLevel | string;
  language: LanguageCode | string;
  clarification_required: boolean;
  clarification_question?: string | null;
  confidence: number;
  do_not_call: boolean;
  safety_hazard_detected: boolean;
  contradiction_detected: boolean;
  explicit_facts: string[];
  inferred_fields: string[];
  additional_notes?: string | null;
}

export interface RAGSource {
  doc_id: string;
  title: string;
  category: string;
  excerpt: string;
  score: number;
  score_interpretation?: string;
  language?: string;
}

export interface RAGQueryResult {
  query: string;
  answer: string;
  sources: RAGSource[];
  top_score: number;
  grounded: boolean;
  grounding_status: 'grounded' | 'partial_fee_only_unknown_repair_cost' | 'unsupported' | string;
  escalate_to_human: boolean;
  escalation_reason?: string | null;
  model_used?: string;
  embedding_backend?: string;
  embedding_model?: string;
  fallback_active?: boolean;
}

export interface RAGDocument {
  doc_id: string;
  title: string;
  category: string;
  content?: string;
  excerpt?: string;
  language?: string;
  tags?: string[];
  source_file?: string;
  metadata?: Record<string, unknown>;
}

export interface NodeExecutionEvent {
  node_name: string;
  agent_name?: string;
  status: 'started' | 'completed' | 'interrupted' | 'error' | 'skipped' | string;
  route_taken?: string | null;
  summary?: string;
  duration_ms?: number;
  error?: string | null;
  timestamp?: string;
}

export interface CallTurn {
  role?: 'agent' | 'customer' | 'system' | 'assistant' | 'user' | string;
  speaker?: string;
  channel?: ChannelType | string;
  text?: string;
  message?: string;
  value?: string;
  language?: string;
  timestamp?: string;
  created_at?: string;
}

export interface AlternativeSlot {
  technician_slot_id: number;
  technician_id: string;
  technician_name?: string;
  slot_label?: string;
  time_slot?: string;
  slot_date?: string;
  zone?: string;
  skills?: string[];
}

export interface CallSessionResponse {
  session_id: string;
  thread_id: string;
  visit_id: string;
  customer_id: string;
  customer_name: string;
  appliance_type: string;
  scheduled_date: string;
  scheduled_slot?: string | null;
  technician_name?: string | null;
  language: LanguageCode | string;
  status: 'active' | 'awaiting_input' | 'interrupted_human_review' | 'completed' | 'ended' | 'error' | string;
  call_outcome?: string | null;
  confirmation_status: string;
  do_not_call: boolean;
  retry_count: number;
  clarification_count: number;
  latest_agent_message: string;
  extracted_details?: Partial<DetailExtraction> | Record<string, unknown> | null;
  decision_reason?: string | null;
  rag_result?: RAGQueryResult | Record<string, unknown> | null;
  human_review_case_id?: string | null;
  available_alternatives?: AlternativeSlot[];
  trace_id?: string | null;
  trace_url?: string | null;
  llm_mode?: string;
  is_simulation?: boolean;
  turns: CallTurn[];
  node_events: NodeExecutionEvent[];
}

export interface ScheduleSlot {
  technician_slot_id: number;
  id?: number;
  technician_id: string;
  technician_name?: string;
  zone?: string;
  skills?: string[];
  slot_date?: string;
  date?: string;
  slot_label?: string;
  time_slot?: string;
  status: string;
  visit_id?: string | null;
  waiting_list_id?: string | null;
  customer_id?: string | null;
  customer_name?: string | null;
  appliance_type?: string | null;
  confirmation_status?: string | null;
  do_not_call?: boolean;
  decision_reason?: string | null;
}

export interface TechnicianScheduleLane {
  technician_id: string;
  name?: string;
  technician_name?: string;
  skills: string[];
  zone?: string;
  slots: ScheduleSlot[];
}

export interface ScheduleResponse {
  date?: string;
  tomorrow_date?: string;
  time_slots?: string[];
  technicians: TechnicianScheduleLane[];
}

export interface WaitingListEntry {
  waiting_list_id: string;
  id?: string;
  customer_id: string;
  customer_name?: string;
  phone?: string;
  priority: number;
  appliance_type: string;
  appliance_problem?: string | null;
  preferred_slots: string[];
  status: string;
  eligible?: boolean;
  skill_match?: boolean;
  matching_technicians?: string[];
  offered_slot_id?: number | null;
  offered_slot_label?: string | null;
  offered_technician_id?: string | null;
  offered_technician_name?: string | null;
  allocated_visit_id?: string | null;
  decision_reason?: string | null;
  response_note?: string | null;
  notes?: string | null;
  updated_at?: string;
}

export interface HumanReviewCase {
  case_id: string;
  id?: string;
  visit_id?: string | null;
  customer_id?: string | null;
  customer_name?: string | null;
  session_id?: string | null;
  thread_id?: string | null;
  category?: string;
  reason?: string;
  escalation_reason?: string;
  urgency?: UrgencyLevel | string;
  status: 'open' | 'resolved' | string;
  proposed_action?: string | null;
  decision_reason?: string | null;
  transcript?: CallTurn[];
  conversation_transcript?: CallTurn[];
  extracted_details?: Record<string, unknown> | null;
  extracted_json?: Record<string, unknown> | null;
  graph_state?: Record<string, unknown> | null;
  rag_result?: RAGQueryResult | Record<string, unknown> | null;
  resolution_action?: string | null;
  resolution_notes?: string | null;
  resolved_by?: string | null;
  resolved_at?: string | null;
  trace_id?: string | null;
  trace_url?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface GraphNodeMeta {
  id: string;
  label?: string;
  name?: string;
  agent?: string;
  type?: string;
  description?: string;
  is_interrupt?: boolean;
}

export interface GraphEdgeMeta {
  source: string;
  target: string;
  label?: string | null;
  conditional?: boolean;
}

export interface GraphTopologyResponse {
  nodes: GraphNodeMeta[];
  edges: GraphEdgeMeta[];
  mermaid?: string;
  entry_point?: string;
  interrupt_nodes?: string[];
}

export interface LogEntry {
  [key: string]: unknown;
}

export interface SqlDemoResponse {
  query?: string;
  sql?: string;
  description?: string;
  columns?: string[];
  rows: Record<string, unknown>[];
  executed_at?: string;
  row_count?: number;
}

export interface MongoDemoResponse {
  collection?: string;
  query?: Record<string, unknown> | string;
  filter?: Record<string, unknown>;
  pipeline?: Record<string, unknown>[];
  description?: string;
  documents: Record<string, unknown>[];
  count?: number;
}

export interface TestCaseMeta {
  case_id: string;
  number?: number;
  title?: string;
  name?: string;
  description?: string;
  scenario?: string;
  category?: string;
  is_mandatory?: boolean;
  mandatory?: boolean;
  expected_result?: string;
  expected?: string;
  visit_id?: string;
  input_summary?: string;
}

export interface TestCaseRunResult {
  case_id: string;
  title?: string;
  name?: string;
  passed: boolean;
  status?: 'pass' | 'fail' | 'passed' | 'failed' | string;
  expected_result?: string;
  actual_result?: string;
  summary?: string;
  duration_ms?: number;
  turns?: CallTurn[];
  conversation_turns?: CallTurn[];
  extracted_json?: Record<string, unknown> | null;
  extracted_details?: Record<string, unknown> | null;
  graph_route?: string[] | string;
  node_events?: NodeExecutionEvent[];
  db_assertions?: Array<{ name?: string; assertion?: string; passed: boolean; detail?: string; expected?: unknown; actual?: unknown }>;
  error?: string | null;
  trace_url?: string | null;
  isolated_fixture?: boolean;
  ran_at?: string;
}

export interface CampaignResult {
  scenario?: string;
  date?: string;
  processed?: number;
  total_processed?: number;
  confirmed?: number;
  cancelled?: number;
  rescheduled?: number;
  pending_followup?: number;
  human_review?: number;
  skipped_dnc?: number;
  skipped_dnc_customers?: string[];
  results?: Array<Record<string, unknown>>;
  summary?: string;
  [key: string]: unknown;
}
