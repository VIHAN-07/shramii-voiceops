import * as React from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  CheckCircle2,
  ExternalLink,
  RefreshCw,
  ShieldAlert,
  UserCheck,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Select,
  Skeleton,
  Textarea,
} from '@/components/ui';
import { EmptyState } from '@/components/shared/EmptyState';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { JsonViewer } from '@/components/shared/JsonViewer';
import { PageHeader } from '@/components/shared/PageHeader';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { api } from '@/services/api';
import type { HumanReviewCase, ScheduleSlot } from '@/types/api';
import { cn, formatLabel, formatTimestamp, safeExternalUrl } from '@/lib/utils';

type ResolveAction = 'approve' | 'confirm' | 'reschedule' | 'cancel' | 'reject' | 'resolve';

const RESOLVE_ACTIONS: Array<{ id: ResolveAction; label: string; variant: 'primary' | 'success' | 'danger' | 'outline' }> = [
  { id: 'approve', label: 'Approve', variant: 'primary' },
  { id: 'confirm', label: 'Confirm', variant: 'success' },
  { id: 'reschedule', label: 'Reschedule', variant: 'outline' },
  { id: 'cancel', label: 'Cancel Visit', variant: 'danger' },
  { id: 'reject', label: 'Reject', variant: 'outline' },
  { id: 'resolve', label: 'Resolve', variant: 'outline' },
];

export default function HumanReview() {
  const [searchParams] = useSearchParams();
  const initialCaseId = searchParams.get('caseId') || '';

  const [statusFilter, setStatusFilter] = React.useState<'open' | 'resolved' | 'all'>('open');
  const [cases, setCases] = React.useState<HumanReviewCase[]>([]);
  const [slots, setSlots] = React.useState<ScheduleSlot[]>([]);
  const [selectedId, setSelectedId] = React.useState(initialCaseId);
  const [detail, setDetail] = React.useState<HumanReviewCase | null>(null);

  const [loading, setLoading] = React.useState(true);
  const [detailLoading, setDetailLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  // Resolution form
  const [selectedAction, setSelectedAction] = React.useState<ResolveAction>('approve');
  const [selectedSlotId, setSelectedSlotId] = React.useState('');
  const [notes, setNotes] = React.useState('');
  const [overrideText, setOverrideText] = React.useState('');
  const [resolving, setResolving] = React.useState(false);
  const [feedback, setFeedback] = React.useState<string | null>(null);

  const loadQueue = React.useCallback(async () => {
    setLoading(true);
    try {
      const [caseList, slotList] = await Promise.all([
        api.getHumanReviews(statusFilter),
        api.getScheduleSlots(),
      ]);
      setCases(caseList);
      setSlots(slotList);
      setError(null);
      if (caseList.length > 0 && (!selectedId || !caseList.some((c) => (c.case_id || c.id) === selectedId))) {
        const match = initialCaseId && caseList.find((c) => (c.case_id || c.id) === initialCaseId);
        setSelectedId(match ? String(match.case_id || match.id) : String(caseList[0].case_id || caseList[0].id));
      } else if (caseList.length === 0) {
        setDetail(null);
        setSelectedId('');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load human review queue');
    } finally {
      setLoading(false);
    }
  }, [statusFilter, initialCaseId, selectedId]);

  React.useEffect(() => {
    void loadQueue();
  }, [statusFilter]); // eslint-disable-line react-hooks/exhaustive-deps

  React.useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    let active = true;
    (async () => {
      setDetailLoading(true);
      try {
        const full = await api.getHumanReviewCase(selectedId);
        if (!active) return;
        setDetail(full);
      } catch (err) {
        if (!active) return;
        const fallback = cases.find((c) => (c.case_id || c.id) === selectedId) ?? null;
        setDetail(fallback);
        setError(err instanceof Error ? err.message : 'Failed to fetch case details');
      } finally {
        if (active) setDetailLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [selectedId, cases]);

  const availableSlots = React.useMemo(
    () =>
      slots.filter((s) =>
        ['available', 'released'].includes((s.status || '').toLowerCase()) ||
        (!s.visit_id && (s.confirmation_status || '').toLowerCase() === 'cancelled')
      ),
    [slots]
  );

  const handleResolve = async (action: ResolveAction) => {
    if (!detail) return;
    const cid = detail.case_id || detail.id;
    if (!cid) return;

    let overrideFields: Record<string, unknown> = {};
    if (overrideText.trim()) {
      try {
        const parsed = JSON.parse(overrideText);
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
          overrideFields = parsed as Record<string, unknown>;
        } else {
          setError('Override fields must be a valid JSON object.');
          return;
        }
      } catch {
        setError('Invalid JSON syntax in Override Fields.');
        return;
      }
    }

    const chosenSlot = availableSlots.find((s) => String(s.technician_slot_id) === selectedSlotId);

    setResolving(true);
    setError(null);
    setFeedback(null);
    try {
      await api.resolveHumanReview(String(cid), {
        action,
        technician_slot_id: chosenSlot ? chosenSlot.technician_slot_id : undefined,
        preferred_slot: chosenSlot ? chosenSlot.slot_label || chosenSlot.time_slot : undefined,
        notes: notes.trim(),
        override_fields: overrideFields,
        resolved_by: 'human_operator',
      });
      setFeedback(`Case ${cid} resolved with action "${action}". Interrupted LangGraph resumed.`);
      setNotes('');
      setOverrideText('');
      setSelectedSlotId('');
      await loadQueue();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to resolve human review case');
    } finally {
      setResolving(false);
    }
  };

  const transcript = detail?.transcript || detail?.conversation_transcript || [];
  const extracted = detail?.extracted_details || detail?.extracted_json || null;
  const traceHref = safeExternalUrl(detail?.trace_url);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Human Review Center"
        description="Inspect escalated safety hazards, ambiguous replies, unsupported price questions, conflicts, and operational errors. Resolving resumes the interrupted LangGraph checkpoint."
        actions={
          <>
            <Select
              aria-label="Filter review status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as 'open' | 'resolved' | 'all')}
            >
              <option value="open">Open Queue</option>
              <option value="resolved">Resolved</option>
              <option value="all">All Cases</option>
            </Select>
            <Button variant="outline" onClick={() => void loadQueue()} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          </>
        }
      />

      {error && <ErrorBanner message={error} onRetry={() => void loadQueue()} />}

      {feedback && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
            <span>{feedback}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="font-medium text-emerald-700 hover:underline"
          >
            Dismiss
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* Queue list */}
        <Card className="lg:col-span-4">
          <CardHeader className="p-4">
            <CardTitle>Escalation Queue ({cases.length})</CardTitle>
            <CardDescription>Select a case to inspect transcript and resume workflow</CardDescription>
          </CardHeader>
          <CardContent className="p-2 max-h-[680px] overflow-y-auto space-y-1.5">
            {loading && cases.length === 0 ? (
              <div className="p-2 space-y-2">
                {Array.from({ length: 4 }).map((_, i) => (
                  <Skeleton key={i} className="h-20 w-full" />
                ))}
              </div>
            ) : cases.length === 0 ? (
              <div className="p-3">
                <EmptyState
                  icon={UserCheck}
                  title="No cases in this queue"
                  description="Trigger a safety hazard, ambiguous reply, or repair-cost question in the Call Simulator to create a live human review case."
                />
              </div>
            ) : (
              cases.map((c) => {
                const cid = String(c.case_id || c.id);
                const active = cid === selectedId;
                return (
                  <button
                    key={cid}
                    type="button"
                    onClick={() => setSelectedId(cid)}
                    className={cn(
                      'w-full text-left rounded-lg border p-3 transition-colors space-y-1.5',
                      active
                        ? 'border-indigo-300 bg-indigo-50/70'
                        : 'border-slate-200 bg-white hover:bg-slate-50'
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-semibold text-indigo-700 truncate">
                        {cid}
                      </span>
                      <div className="flex items-center gap-1 shrink-0">
                        {c.urgency && <StatusBadge status={c.urgency} />}
                        <StatusBadge status={c.status} />
                      </div>
                    </div>
                    <p className="text-xs font-medium text-slate-900 line-clamp-1">
                      {c.customer_name || c.visit_id || c.category || 'Escalated Case'}
                    </p>
                    <p className="text-[11px] text-slate-600 line-clamp-2">
                      {c.escalation_reason || c.reason || c.proposed_action || 'Pending human review'}
                    </p>
                    <p className="font-mono text-[10px] text-slate-400">
                      {formatTimestamp(c.created_at || c.updated_at)}
                    </p>
                  </button>
                );
              })
            )}
          </CardContent>
        </Card>

        {/* Inspection & Resolution Panel */}
        <div className="lg:col-span-8 space-y-4">
          {!detail ? (
            <Card>
              <CardContent className="p-8">
                <EmptyState
                  icon={ShieldAlert}
                  title="Select an escalation case"
                  description="Choose any open or resolved case from the queue to inspect the transcript, extracted JSON, graph state, and resolution controls."
                />
              </CardContent>
            </Card>
          ) : detailLoading ? (
            <Card>
              <CardContent className="p-6 space-y-3">
                <Skeleton className="h-8 w-1/2" />
                <Skeleton className="h-40 w-full" />
                <Skeleton className="h-32 w-full" />
              </CardContent>
            </Card>
          ) : (
            <>
              <Card>
                <CardHeader className="p-5 flex flex-col sm:flex-row sm:items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-semibold text-indigo-700">
                        {detail.case_id || detail.id}
                      </span>
                      <StatusBadge status={detail.status} />
                      {detail.urgency && <StatusBadge status={detail.urgency} />}
                      {detail.category && <Badge tone="slate">{formatLabel(detail.category)}</Badge>}
                    </div>
                    <CardTitle className="text-base">
                      {detail.customer_name || detail.customer_id || 'Customer'}{' '}
                      {detail.visit_id ? `· ${detail.visit_id}` : ''}
                    </CardTitle>
                    <CardDescription>
                      Created {formatTimestamp(detail.created_at)}
                      {detail.thread_id ? ` · Thread ${detail.thread_id}` : ''}
                    </CardDescription>
                  </div>
                  {traceHref && (
                    <a
                      href={traceHref}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:underline shrink-0"
                    >
                      LangSmith Trace
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  )}
                </CardHeader>

                <CardContent className="p-5 space-y-4 text-xs">
                  {/* Escalation reason + proposed action */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 space-y-1">
                      <p className="text-[10px] font-semibold uppercase tracking-wide text-amber-800">
                        Escalation Reason
                      </p>
                      <p className="text-amber-950 leading-relaxed">
                        {detail.escalation_reason || detail.reason || 'Not specified'}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-1">
                      <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                        Proposed Agent Action
                      </p>
                      <p className="text-slate-800 leading-relaxed">
                        {detail.proposed_action || detail.decision_reason || 'Awaiting operator guidance'}
                      </p>
                    </div>
                  </div>

                  {/* Conversation Transcript */}
                  <div className="space-y-2">
                    <h4 className="font-semibold text-slate-900">Conversation Transcript</h4>
                    {transcript.length === 0 ? (
                      <p className="text-slate-500">No transcript turns attached to this case.</p>
                    ) : (
                      <div className="max-h-56 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50/70 p-3 space-y-2">
                        {transcript.map((turn, idx) => (
                          <div key={idx} className="rounded-md bg-white border border-slate-200 px-3 py-2">
                            <div className="flex items-center justify-between gap-2 text-[10px] text-slate-400 mb-0.5">
                              <span className="font-semibold uppercase text-slate-600">
                                {turn.role || turn.speaker || 'turn'}
                                {turn.channel ? ` · ${turn.channel}` : ''}
                              </span>
                              <span className="font-mono">{formatTimestamp(turn.timestamp || turn.created_at)}</span>
                            </div>
                            <p className="text-slate-800 whitespace-pre-wrap">
                              {turn.text || turn.message || turn.value}
                            </p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Extracted JSON & Graph State */}
                  <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
                    <JsonViewer
                      title="Extracted DetailExtraction JSON"
                      data={extracted}
                      maxHeightClass="max-h-56"
                    />
                    <JsonViewer
                      title="LangGraph Checkpoint State"
                      data={detail.graph_state ?? detail.rag_result ?? null}
                      maxHeightClass="max-h-56"
                      emptyText="No checkpoint snapshot included."
                    />
                  </div>
                </CardContent>
              </Card>

              {/* Resolution Controls */}
              <Card>
                <CardHeader className="p-5">
                  <CardTitle>
                    {detail.status === 'open' ? 'Operator Resolution & LangGraph Resume' : 'Resolution Audit'}
                  </CardTitle>
                  <CardDescription>
                    {detail.status === 'open'
                      ? 'Submitting an action calls POST /human-review/{id}/resolve and resumes the interrupted LangGraph checkpoint.'
                      : 'This case has already been resolved.'}
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-5 space-y-4">
                  {detail.status !== 'open' ? (
                    <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3.5 text-xs text-emerald-900 space-y-1">
                      <p>
                        <strong>Action:</strong> {detail.resolution_action || 'resolved'} ·{' '}
                        <strong>By:</strong> {detail.resolved_by || 'human_operator'} ·{' '}
                        <span className="font-mono">{formatTimestamp(detail.resolved_at)}</span>
                      </p>
                      {detail.resolution_notes && <p>{detail.resolution_notes}</p>}
                    </div>
                  ) : (
                    <>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                        <div>
                          <label htmlFor="hr-slot-select" className="block text-xs font-medium text-slate-700 mb-1">
                            Slot Picker (optional, for Reschedule)
                          </label>
                          <Select
                            id="hr-slot-select"
                            className="w-full"
                            value={selectedSlotId}
                            onChange={(e) => setSelectedSlotId(e.target.value)}
                          >
                            <option value="">— No slot change —</option>
                            {availableSlots.map((slot) => (
                              <option key={slot.technician_slot_id} value={slot.technician_slot_id}>
                                {slot.technician_id} · {slot.technician_name || ''} ·{' '}
                                {slot.slot_label || slot.time_slot}
                              </option>
                            ))}
                          </Select>
                        </div>

                        <div>
                          <label htmlFor="hr-action-select" className="block text-xs font-medium text-slate-700 mb-1">
                            Primary Action
                          </label>
                          <Select
                            id="hr-action-select"
                            className="w-full"
                            value={selectedAction}
                            onChange={(e) => setSelectedAction(e.target.value as ResolveAction)}
                          >
                            {RESOLVE_ACTIONS.map((a) => (
                              <option key={a.id} value={a.id}>
                                {a.label}
                              </option>
                            ))}
                          </Select>
                        </div>
                      </div>

                      <div>
                        <label htmlFor="hr-notes" className="block text-xs font-medium text-slate-700 mb-1">
                          Reviewer Notes
                        </label>
                        <Textarea
                          id="hr-notes"
                          rows={2}
                          value={notes}
                          onChange={(e) => setNotes(e.target.value)}
                          placeholder="Document safety guidance given, verified slot, or pricing follow-up…"
                        />
                      </div>

                      <div>
                        <label htmlFor="hr-override" className="block text-xs font-medium text-slate-700 mb-1">
                          Override Fields JSON (optional)
                        </label>
                        <Textarea
                          id="hr-override"
                          rows={2}
                          value={overrideText}
                          onChange={(e) => setOverrideText(e.target.value)}
                          placeholder='{"urgency": "high", "landmark": "Near Metro Gate 2"}'
                          className="font-mono text-xs"
                        />
                      </div>

                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        {RESOLVE_ACTIONS.map((a) => (
                          <Button
                            key={a.id}
                            variant={a.variant}
                            size="sm"
                            disabled={resolving}
                            onClick={() => void handleResolve(a.id)}
                          >
                            {resolving && selectedAction === a.id ? 'Resuming…' : a.label}
                          </Button>
                        ))}
                      </div>
                    </>
                  )}
                </CardContent>
              </Card>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
