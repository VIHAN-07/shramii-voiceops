import * as React from 'react';
import {
  CheckCircle2,
  ListChecks,
  RefreshCw,
  Send,
  ThumbsDown,
  ThumbsUp,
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
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui';
import { EmptyState } from '@/components/shared/EmptyState';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { PageHeader } from '@/components/shared/PageHeader';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { api } from '@/services/api';
import type { ScheduleSlot, WaitingListEntry } from '@/types/api';
import { formatAppliance } from '@/lib/utils';

export default function WaitingList() {
  const [entries, setEntries] = React.useState<WaitingListEntry[]>([]);
  const [slots, setSlots] = React.useState<ScheduleSlot[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [feedback, setFeedback] = React.useState<string | null>(null);
  const [busyId, setBusyId] = React.useState<string | null>(null);

  // Offer dialog
  const [offerEntry, setOfferEntry] = React.useState<WaitingListEntry | null>(null);
  const [selectedSlotId, setSelectedSlotId] = React.useState<string>('');
  const [offerReason, setOfferReason] = React.useState('Freed slot matches priority, skill, and preferred window');
  const [offering, setOffering] = React.useState(false);

  const loadData = React.useCallback(async () => {
    setLoading(true);
    try {
      const [wlList, slotList] = await Promise.all([api.getWaitingList(), api.getScheduleSlots()]);
      setEntries(wlList);
      setSlots(slotList);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load waiting list');
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadData();
  }, [loadData]);

  const availableSlots = React.useMemo(
    () =>
      slots.filter((s) =>
        ['available', 'released'].includes((s.status || '').toLowerCase()) ||
        (!s.visit_id && (s.confirmation_status || '').toLowerCase() === 'cancelled')
      ),
    [slots]
  );

  const openOfferModal = (entry: WaitingListEntry) => {
    setOfferEntry(entry);
    const matching = availableSlots.find((s) =>
      (s.skills || []).map((k) => k.toLowerCase()).includes(entry.appliance_type.toLowerCase())
    );
    setSelectedSlotId(
      String((matching || availableSlots[0])?.technician_slot_id ?? '')
    );
    setOfferReason(
      `Offering available slot to ${entry.customer_name || entry.waiting_list_id} (priority P${entry.priority}); explicit acceptance required before booking.`
    );
  };

  const handleSendOffer = async () => {
    if (!offerEntry || !selectedSlotId) return;
    setOffering(true);
    setError(null);
    try {
      await api.offerWaitlistSlot(offerEntry.waiting_list_id, {
        technician_slot_id: Number(selectedSlotId),
        reason: offerReason,
      });
      setOfferEntry(null);
      setFeedback(
        `Offer sent to ${offerEntry.customer_name || offerEntry.waiting_list_id}. Slot is NOT booked until the customer explicitly accepts.`
      );
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send waiting-list offer');
    } finally {
      setOffering(false);
    }
  };

  const handleRespond = async (entry: WaitingListEntry, accepted: boolean) => {
    setBusyId(entry.waiting_list_id);
    setError(null);
    try {
      await api.respondWaitlistOffer(entry.waiting_list_id, {
        accepted,
        response_note: accepted
          ? 'Customer explicitly accepted the offered time slot in simulation.'
          : 'Customer declined the offered slot; keep on waiting list.',
      });
      setFeedback(
        accepted
          ? `${entry.customer_name || entry.waiting_list_id} accepted — backend allocated slot atomically.`
          : `${entry.customer_name || entry.waiting_list_id} declined — slot remains unbooked and available for next eligible customer.`
      );
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to record waiting-list response');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Waiting List"
        description="Priority-ordered customers waiting for cancelled/released slots. Explicit acceptance is strictly required before any slot is booked."
        actions={
          <Button variant="outline" onClick={() => void loadData()} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </Button>
        }
      />

      {error && <ErrorBanner message={error} onRetry={() => void loadData()} />}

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

      {/* Available slots summary */}
      <Card>
        <CardContent className="p-4 flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-0.5">
            <p className="text-xs font-semibold text-slate-900">
              Currently Available Slots ({availableSlots.length})
            </p>
            <p className="text-[11px] text-slate-500">
              Cancel a visit (e.g. VIS-003 for AC) to release a 09:00-11:00 slot for WL-001.
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {availableSlots.length === 0 ? (
              <Badge tone="amber">No open slots right now</Badge>
            ) : (
              availableSlots.map((s) => (
                <Badge key={s.technician_slot_id} tone="emerald" className="font-mono">
                  {s.technician_id} · {s.slot_label || s.time_slot}
                </Badge>
              ))
            )}
          </div>
        </CardContent>
      </Card>

      {/* Waiting list table */}
      <Card>
        {loading && entries.length === 0 ? (
          <CardContent className="p-5 space-y-3">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-14 w-full" />
            ))}
          </CardContent>
        ) : entries.length === 0 ? (
          <CardContent className="p-6">
            <EmptyState
              icon={ListChecks}
              title="Waiting list is empty"
              description="Seeded waiting-list customers will appear here once loaded from PostgreSQL."
            />
          </CardContent>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>WL ID</TableHead>
                <TableHead>Priority</TableHead>
                <TableHead>Customer</TableHead>
                <TableHead>Appliance</TableHead>
                <TableHead>Preferred Slots</TableHead>
                <TableHead>Eligibility</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Decision Reason</TableHead>
                <TableHead className="text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {entries.map((entry) => {
                const statusLower = (entry.status || '').toLowerCase();
                const isOffered = statusLower === 'offered';
                const isBooked = ['accepted', 'allocated'].includes(statusLower);
                const isBusy = busyId === entry.waiting_list_id;

                return (
                  <TableRow key={entry.waiting_list_id}>
                    <TableCell className="font-mono font-semibold text-indigo-700">
                      {entry.waiting_list_id}
                    </TableCell>
                    <TableCell>
                      <Badge tone={entry.priority === 1 ? 'indigo' : 'slate'} className="font-mono">
                        P{entry.priority}
                      </Badge>
                    </TableCell>
                    <TableCell>
                      <p className="font-medium text-slate-900">
                        {entry.customer_name || entry.customer_id}
                      </p>
                      <p className="text-[11px] font-mono text-slate-500">
                        {entry.phone || entry.customer_id}
                      </p>
                    </TableCell>
                    <TableCell>{formatAppliance(entry.appliance_type)}</TableCell>
                    <TableCell>
                      <div className="flex flex-wrap gap-1">
                        {(entry.preferred_slots || []).map((slot) => (
                          <span
                            key={slot}
                            className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-700"
                          >
                            {slot}
                          </span>
                        ))}
                      </div>
                    </TableCell>
                    <TableCell>
                      {entry.eligible === true || entry.skill_match === true ? (
                        <Badge tone="emerald">Skill Match</Badge>
                      ) : entry.eligible === false ? (
                        <Badge tone="slate">Not Eligible</Badge>
                      ) : (
                        <Badge tone="sky">Check Slots</Badge>
                      )}
                    </TableCell>
                    <TableCell>
                      <div className="space-y-1">
                        <StatusBadge status={entry.status} />
                        {entry.offered_slot_label && (
                          <p className="font-mono text-[10px] text-slate-500">
                            {entry.offered_technician_id} {entry.offered_slot_label}
                          </p>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="max-w-[220px]">
                      <p className="text-[11px] text-slate-600 line-clamp-2">
                        {entry.decision_reason || entry.response_note || '—'}
                      </p>
                    </TableCell>
                    <TableCell className="text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        {!isBooked && !isOffered && (
                          <Button
                            variant="outline"
                            size="xs"
                            disabled={availableSlots.length === 0 || isBusy}
                            onClick={() => openOfferModal(entry)}
                          >
                            <Send className="h-3 w-3" />
                            Offer Slot
                          </Button>
                        )}
                        {isOffered && (
                          <>
                            <Button
                              variant="success"
                              size="xs"
                              disabled={isBusy}
                              onClick={() => void handleRespond(entry, true)}
                            >
                              <ThumbsUp className="h-3 w-3" />
                              Simulate Accept
                            </Button>
                            <Button
                              variant="outline"
                              size="xs"
                              disabled={isBusy}
                              onClick={() => void handleRespond(entry, false)}
                              className="text-rose-700 border-rose-200 hover:bg-rose-50"
                            >
                              <ThumbsDown className="h-3 w-3" />
                              Decline
                            </Button>
                          </>
                        )}
                        {isBooked && (
                          <span className="font-mono text-[10px] text-emerald-700">
                            Booked {entry.allocated_visit_id || ''}
                          </span>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </Card>

      {/* Offer Slot Modal */}
      <Dialog
        open={!!offerEntry}
        onClose={() => !offering && setOfferEntry(null)}
        title={
          offerEntry
            ? `Offer Available Slot · ${offerEntry.customer_name || offerEntry.waiting_list_id}`
            : 'Offer Available Slot'
        }
        description="Sending an offer sets status to 'offered'. Explicit customer acceptance is required before the database allocates the slot."
      >
        {offerEntry && (
          <div className="space-y-4">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs space-y-1">
              <p>
                <strong>Appliance:</strong> {formatAppliance(offerEntry.appliance_type)} ·{' '}
                <strong>Priority:</strong> P{offerEntry.priority}
              </p>
              <p>
                <strong>Preferred Windows:</strong>{' '}
                {(offerEntry.preferred_slots || []).join(', ') || 'Any'}
              </p>
            </div>

            <div>
              <label htmlFor="wl-slot-select" className="block text-xs font-medium text-slate-700 mb-1">
                Available technician slot
              </label>
              <Select
                id="wl-slot-select"
                className="w-full"
                value={selectedSlotId}
                onChange={(e) => setSelectedSlotId(e.target.value)}
              >
                {availableSlots.map((slot) => {
                  const skillMatch = (slot.skills || [])
                    .map((s) => s.toLowerCase())
                    .includes(offerEntry.appliance_type.toLowerCase());
                  return (
                    <option key={slot.technician_slot_id} value={slot.technician_slot_id}>
                      {slot.technician_id} · {slot.technician_name || ''} · {slot.slot_label || slot.time_slot}{' '}
                      {skillMatch ? '[Skill Match]' : '[Check Skill]'}
                    </option>
                  );
                })}
              </Select>
            </div>

            <div>
              <label htmlFor="wl-offer-reason" className="block text-xs font-medium text-slate-700 mb-1">
                Offer rationale
              </label>
              <Input
                id="wl-offer-reason"
                value={offerReason}
                onChange={(e) => setOfferReason(e.target.value)}
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <Button variant="outline" onClick={() => setOfferEntry(null)} disabled={offering}>
                Cancel
              </Button>
              <Button
                variant="primary"
                onClick={handleSendOffer}
                disabled={offering || !selectedSlotId}
              >
                {offering ? 'Sending…' : 'Send Slot Offer'}
              </Button>
            </div>
          </div>
        )}
      </Dialog>
    </div>
  );
}
