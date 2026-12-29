import * as React from 'react';
import {
  AlertTriangle,
  CalendarDays,
  CheckCircle2,
  MapPin,
  Plus,
  RefreshCw,
  Wrench,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  CardContent,
  Dialog,
  Input,
  Select,
  Skeleton,
} from '@/components/ui';
import { EmptyState } from '@/components/shared/EmptyState';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { PageHeader } from '@/components/shared/PageHeader';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { api, ApiError } from '@/services/api';
import type {
  AlternativeSlot,
  ScheduleResponse,
  ScheduleSlot,
  VisitRecord,
  WaitingListEntry,
} from '@/types/api';
import {
  cn,
  FIXED_TIME_SLOTS,
  formatAppliance,
  formatDateIST,
} from '@/lib/utils';

function slotCardStyle(slot: ScheduleSlot): string {
  const status = (slot.confirmation_status || slot.status || '').toLowerCase();
  if (status === 'confirmed') return 'border-emerald-200 bg-emerald-50/70';
  if (status === 'cancelled') return 'border-rose-200 bg-rose-50/50 border-dashed';
  if (status === 'safety_escalated') return 'border-rose-300 bg-rose-50';
  if (status === 'human_review' || status === 'pending_followup' || status === 'unconfirmed')
    return 'border-amber-200 bg-amber-50/70';
  if (status === 'rescheduled' || status === 'allocated_from_waitlist')
    return 'border-sky-200 bg-sky-50/70';
  if (status === 'dnc_paused') return 'border-violet-200 bg-violet-50/70';
  if (status === 'available' || status === 'released') return 'border-slate-200 bg-white border-dashed';
  return 'border-indigo-200 bg-indigo-50/40';
}

export default function Schedule() {
  const [date, setDate] = React.useState<string>(() => formatDateIST(1));
  const [schedule, setSchedule] = React.useState<ScheduleResponse | null>(null);
  const [visits, setVisits] = React.useState<VisitRecord[]>([]);
  const [waitlist, setWaitlist] = React.useState<WaitingListEntry[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  // Assignment modal state
  const [modalOpen, setModalOpen] = React.useState(false);
  const [targetSlot, setTargetSlot] = React.useState<ScheduleSlot | null>(null);
  const [assignMode, setAssignMode] = React.useState<'visit' | 'waitlist'>('visit');
  const [selectedVisitId, setSelectedVisitId] = React.useState('');
  const [selectedWlId, setSelectedWlId] = React.useState('');
  const [reason, setReason] = React.useState('Dispatcher manual slot assignment');
  const [submitting, setSubmitting] = React.useState(false);
  const [conflictError, setConflictError] = React.useState<string | null>(null);
  const [alternatives, setAlternatives] = React.useState<AlternativeSlot[]>([]);
  const [successMsg, setSuccessMsg] = React.useState<string | null>(null);

  const loadData = React.useCallback(async (targetDate?: string) => {
    setLoading(true);
    try {
      const [schedRes, visitsRes, wlRes] = await Promise.all([
        api.getSchedule(targetDate),
        api.getVisits(),
        api.getWaitingList(),
      ]);
      setSchedule(schedRes);
      if (!targetDate && (schedRes.date || schedRes.tomorrow_date)) {
        setDate(schedRes.date || schedRes.tomorrow_date || formatDateIST(1));
      }
      setVisits(visitsRes);
      setWaitlist(wlRes);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load technician schedule');
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadData(date);
  }, [date, loadData]);

  const timeSlots = schedule?.time_slots?.length ? schedule.time_slots : [...FIXED_TIME_SLOTS];

  const openAssignModal = (slot: ScheduleSlot) => {
    setTargetSlot(slot);
    setConflictError(null);
    setAlternatives([]);
    setAssignMode('visit');
    setSelectedVisitId(slot.visit_id || visits[0]?.visit_id || '');
    setSelectedWlId(waitlist[0]?.waiting_list_id || '');
    setReason('Dispatcher manual slot assignment');
    setModalOpen(true);
  };

  const handleAssignSubmit = async (slotIdOverride?: number) => {
    const slotId = slotIdOverride ?? targetSlot?.technician_slot_id;
    if (!slotId) return;
    setSubmitting(true);
    setConflictError(null);
    setAlternatives([]);
    try {
      await api.assignSchedule({
        visit_id: assignMode === 'visit' ? selectedVisitId : null,
        waiting_list_id: assignMode === 'waitlist' ? selectedWlId : null,
        technician_slot_id: slotId,
        reason,
      });
      setModalOpen(false);
      setSuccessMsg(
        `Assigned ${assignMode === 'visit' ? selectedVisitId : selectedWlId} to slot #${slotId} (verified by PostgreSQL constraints).`
      );
      await loadData(date);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setConflictError(err.detail || 'Double-booking conflict detected by PostgreSQL.');
        setAlternatives(err.alternatives);
      } else {
        setConflictError(err instanceof Error ? err.message : 'Schedule assignment failed');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Technician Schedule"
        description="3-technician lane grid across fixed 2-hour IST windows with PostgreSQL double-booking enforcement (EXCLUDE + partial unique index)."
        actions={
          <>
            <Input
              type="date"
              aria-label="Schedule date"
              value={date}
              onChange={(e) => setDate(e.target.value)}
              className="w-40 font-mono text-xs"
            />
            <Button variant="outline" onClick={() => void loadData(date)} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          </>
        }
      />

      {error && <ErrorBanner message={error} onRetry={() => void loadData(date)} />}

      {successMsg && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
            <span>{successMsg}</span>
          </div>
          <button
            type="button"
            onClick={() => setSuccessMsg(null)}
            className="font-medium text-emerald-700 hover:underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Legend */}
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
        <span className="font-medium text-slate-500 mr-1">Legend:</span>
        <Badge tone="emerald">Confirmed / Available</Badge>
        <Badge tone="indigo">Booked</Badge>
        <Badge tone="sky">Rescheduled / Waitlist</Badge>
        <Badge tone="amber">Pending / Review</Badge>
        <Badge tone="rose">Cancelled / Safety</Badge>
        <Badge tone="violet">DNC Paused</Badge>
      </div>

      {/* Calendar Grid */}
      {loading && !schedule ? (
        <Card>
          <CardContent className="p-5 space-y-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-28 w-full" />
            ))}
          </CardContent>
        </Card>
      ) : !schedule?.technicians || schedule.technicians.length === 0 ? (
        <EmptyState
          icon={CalendarDays}
          title="No technician lanes found"
          description="Verify that demo data has been seeded in PostgreSQL for the selected date."
        />
      ) : (
        <div className="overflow-x-auto pb-2">
          <div className="min-w-[880px] rounded-xl border border-slate-200 bg-white shadow-card overflow-hidden">
            {/* Header row */}
            <div className="grid grid-cols-[220px_repeat(4,minmax(160px,1fr))] border-b border-slate-200 bg-slate-50/90">
              <div className="px-4 py-3 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Technician
              </div>
              {timeSlots.map((label) => (
                <div
                  key={label}
                  className="border-l border-slate-200 px-3 py-3 text-xs font-semibold font-mono text-slate-700 text-center"
                >
                  {label}
                </div>
              ))}
            </div>

            {/* Technician lanes */}
            <div className="divide-y divide-slate-200">
              {schedule.technicians.map((tech) => (
                <div
                  key={tech.technician_id}
                  className="grid grid-cols-[220px_repeat(4,minmax(160px,1fr))]"
                >
                  {/* Technician info column */}
                  <div className="p-4 bg-white flex flex-col justify-between gap-2">
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] font-semibold text-indigo-700">
                          {tech.technician_id}
                        </span>
                        {tech.zone && (
                          <span className="inline-flex items-center gap-1 text-[10px] text-slate-500">
                            <MapPin className="h-3 w-3" />
                            {tech.zone}
                          </span>
                        )}
                      </div>
                      <p className="mt-0.5 text-sm font-semibold text-slate-900">
                        {tech.technician_name || tech.name}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {(tech.skills || []).map((skill) => (
                        <span
                          key={skill}
                          className="inline-flex items-center gap-1 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600"
                        >
                          <Wrench className="h-2.5 w-2.5" />
                          {formatAppliance(skill)}
                        </span>
                      ))}
                    </div>
                  </div>

                  {/* Time slot cells */}
                  {timeSlots.map((label) => {
                    const slot = tech.slots.find(
                      (s) => (s.slot_label || s.time_slot) === label
                    );
                    if (!slot) {
                      return (
                        <div
                          key={label}
                          className="border-l border-slate-100 p-3 bg-slate-50/40 flex items-center justify-center text-[11px] text-slate-400"
                        >
                          Unscheduled
                        </div>
                      );
                    }

                    const isAvailable =
                      ['available', 'released'].includes((slot.status || '').toLowerCase()) ||
                      (!slot.visit_id && (slot.confirmation_status || '').toLowerCase() === 'cancelled');

                    return (
                      <div key={label} className="border-l border-slate-100 p-2.5 flex">
                        <button
                          type="button"
                          onClick={() => openAssignModal(slot)}
                          className={cn(
                            'w-full rounded-lg border p-2.5 text-left transition-all hover:shadow-sm hover:border-indigo-400 flex flex-col justify-between gap-2 min-h-[116px]',
                            slotCardStyle(slot)
                          )}
                        >
                          {slot.visit_id || slot.customer_name ? (
                            <>
                              <div className="space-y-1">
                                <div className="flex items-center justify-between gap-1">
                                  <span className="font-mono text-[10px] font-semibold text-slate-600">
                                    {slot.visit_id || slot.waiting_list_id}
                                  </span>
                                  {slot.do_not_call && <Badge tone="violet">DNC</Badge>}
                                </div>
                                <p className="text-xs font-semibold text-slate-900 leading-tight line-clamp-1">
                                  {slot.customer_name || slot.customer_id}
                                </p>
                                <p className="text-[11px] text-slate-600">
                                  {formatAppliance(slot.appliance_type)}
                                </p>
                              </div>
                              <div className="flex flex-wrap items-center justify-between gap-1">
                                <StatusBadge status={slot.confirmation_status || slot.status} />
                                {slot.waiting_list_id && (
                                  <Badge tone="sky">WL</Badge>
                                )}
                              </div>
                            </>
                          ) : (
                            <div className="flex flex-col items-center justify-center flex-1 text-center gap-1 py-2">
                              <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-emerald-50 text-emerald-700">
                                <Plus className="h-3.5 w-3.5" />
                              </span>
                              <span className="text-[11px] font-medium text-emerald-700">
                                {isAvailable ? 'Available Slot' : slot.status}
                              </span>
                              <span className="text-[10px] text-slate-400 font-mono">
                                Click to assign
                              </span>
                            </div>
                          )}
                        </button>
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Assign / Move Slot Modal */}
      <Dialog
        open={modalOpen}
        onClose={() => !submitting && setModalOpen(false)}
        title={
          targetSlot
            ? `Assign / Move · ${targetSlot.technician_id} (${targetSlot.slot_label || targetSlot.time_slot})`
            : 'Assign Slot'
        }
        description="Assigning to an already booked slot intentionally exercises the PostgreSQL double-booking constraint and returns 409 Conflict with alternative slots."
      >
        <div className="space-y-4">
          <div className="flex gap-2">
            <Button
              variant={assignMode === 'visit' ? 'primary' : 'outline'}
              size="sm"
              onClick={() => setAssignMode('visit')}
            >
              Existing Visit
            </Button>
            <Button
              variant={assignMode === 'waitlist' ? 'primary' : 'outline'}
              size="sm"
              onClick={() => setAssignMode('waitlist')}
            >
              Waiting List Entry
            </Button>
          </div>

          {assignMode === 'visit' ? (
            <div>
              <label htmlFor="assign-visit-select" className="block text-xs font-medium text-slate-700 mb-1">
                Select visit
              </label>
              <Select
                id="assign-visit-select"
                className="w-full"
                value={selectedVisitId}
                onChange={(e) => setSelectedVisitId(e.target.value)}
              >
                {visits.map((v) => (
                  <option key={v.visit_id} value={v.visit_id}>
                    {v.visit_id} · {v.customer_name || v.customer_id} ({formatAppliance(v.appliance_type)} · current:{' '}
                    {v.technician_id} {v.scheduled_slot || v.time_slot})
                  </option>
                ))}
              </Select>
            </div>
          ) : (
            <div>
              <label htmlFor="assign-wl-select" className="block text-xs font-medium text-slate-700 mb-1">
                Select waiting-list customer
              </label>
              <Select
                id="assign-wl-select"
                className="w-full"
                value={selectedWlId}
                onChange={(e) => setSelectedWlId(e.target.value)}
              >
                {waitlist.map((w) => (
                  <option key={w.waiting_list_id} value={w.waiting_list_id}>
                    {w.waiting_list_id} · P{w.priority} · {w.customer_name || w.customer_id} (
                    {formatAppliance(w.appliance_type)})
                  </option>
                ))}
              </Select>
            </div>
          )}

          <div>
            <label htmlFor="assign-reason" className="block text-xs font-medium text-slate-700 mb-1">
              Dispatcher reason
            </label>
            <Input
              id="assign-reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Reason for moving or allocating this slot"
            />
          </div>

          {conflictError && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 space-y-2.5 text-xs text-rose-900">
              <div className="flex items-start gap-2">
                <AlertTriangle className="h-4 w-4 text-rose-600 shrink-0 mt-0.5" />
                <div>
                  <p className="font-semibold">409 Scheduling Conflict Prevented</p>
                  <p className="mt-0.5 text-rose-800">{conflictError}</p>
                </div>
              </div>
              {alternatives.length > 0 && (
                <div className="pt-2 border-t border-rose-200 space-y-1.5">
                  <p className="font-medium text-rose-900">Available alternative slots (click to assign):</p>
                  <div className="flex flex-wrap gap-1.5">
                    {alternatives.map((alt) => (
                      <Button
                        key={alt.technician_slot_id}
                        variant="outline"
                        size="xs"
                        className="bg-white border-emerald-300 text-emerald-800 hover:bg-emerald-50 font-mono"
                        disabled={submitting}
                        onClick={() => void handleAssignSubmit(alt.technician_slot_id)}
                      >
                        {alt.technician_id} · {alt.slot_label || alt.time_slot}
                      </Button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" onClick={() => setModalOpen(false)} disabled={submitting}>
              Cancel
            </Button>
            <Button
              variant="primary"
              onClick={() => void handleAssignSubmit()}
              disabled={submitting || (assignMode === 'visit' ? !selectedVisitId : !selectedWlId)}
            >
              {submitting ? 'Saving…' : 'Assign Slot'}
            </Button>
          </div>
        </div>
      </Dialog>
    </div>
  );
}
