import * as React from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Eye, PhoneCall, RefreshCw, Search, Users } from 'lucide-react';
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
import { JsonViewer } from '@/components/shared/JsonViewer';
import { PageHeader } from '@/components/shared/PageHeader';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { api } from '@/services/api';
import type { VisitRecord } from '@/types/api';
import { formatAppliance, formatTimestamp } from '@/lib/utils';

export default function CustomersVisits() {
  const [searchParams] = useSearchParams();
  const [visits, setVisits] = React.useState<VisitRecord[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [query, setQuery] = React.useState('');
  const [statusFilter, setStatusFilter] = React.useState(searchParams.get('status') || 'all');
  const [techFilter, setTechFilter] = React.useState('all');
  const [dncOnly, setDncOnly] = React.useState(searchParams.get('dnc') === 'true');

  // Detail modal
  const [selected, setSelected] = React.useState<VisitRecord | null>(null);
  const [detailLoading, setDetailLoading] = React.useState(false);
  const [detailError, setDetailError] = React.useState<string | null>(null);

  const loadVisits = React.useCallback(async () => {
    setLoading(true);
    try {
      const list = await api.getVisits();
      setVisits(list);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load customers & visits');
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadVisits();
  }, [loadVisits]);

  const techOptions = React.useMemo(() => {
    const set = new Set<string>();
    visits.forEach((v) => {
      if (v.technician_id) set.add(v.technician_id);
    });
    return Array.from(set).sort();
  }, [visits]);

  const statusOptions = React.useMemo(() => {
    const set = new Set<string>();
    visits.forEach((v) => {
      if (v.confirmation_status) set.add(v.confirmation_status);
    });
    return Array.from(set).sort();
  }, [visits]);

  const filtered = React.useMemo(() => {
    const q = query.trim().toLowerCase();
    return visits.filter((v) => {
      if (dncOnly && !v.do_not_call) return false;
      if (statusFilter !== 'all' && v.confirmation_status !== statusFilter) return false;
      if (techFilter !== 'all' && v.technician_id !== techFilter) return false;
      if (!q) return true;
      return [
        v.visit_id,
        v.customer_id,
        v.customer_name,
        v.phone,
        v.customer_phone,
        v.appliance_type,
        v.landmark,
        v.technician_name,
        v.technician_id,
      ]
        .filter(Boolean)
        .some((val) => String(val).toLowerCase().includes(q));
    });
  }, [visits, query, statusFilter, techFilter, dncOnly]);

  const openDetail = async (visit: VisitRecord) => {
    setSelected(visit);
    setDetailError(null);
    setDetailLoading(true);
    try {
      const full = await api.getVisit(visit.visit_id);
      setSelected(full);
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : 'Unable to fetch full visit history');
    } finally {
      setDetailLoading(false);
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Customers & Visits"
        description="Searchable operational directory of fictional customer appointments, confirmation states, DNC flags, and call histories."
        actions={
          <Button variant="outline" onClick={() => void loadVisits()} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </Button>
        }
      />

      {error && <ErrorBanner message={error} onRetry={() => void loadVisits()} />}

      {/* Filters */}
      <Card>
        <CardContent className="p-4 flex flex-col md:flex-row md:items-center gap-3">
          <div className="relative flex-1 min-w-[200px]">
            <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search visit ID, customer, phone, appliance, landmark…"
              className="pl-9"
              aria-label="Search customers and visits"
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="all">All Statuses</option>
              {statusOptions.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </Select>
            <Select
              aria-label="Filter by technician"
              value={techFilter}
              onChange={(e) => setTechFilter(e.target.value)}
            >
              <option value="all">All Technicians</option>
              {techOptions.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </Select>
            <label className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 h-9 text-xs font-medium text-slate-700 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={dncOnly}
                onChange={(e) => setDncOnly(e.target.checked)}
                className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
              />
              DNC Only
            </label>
          </div>
        </CardContent>
      </Card>

      {/* Table */}
      <Card>
        {loading && visits.length === 0 ? (
          <CardContent className="p-5 space-y-3">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-11 w-full" />
            ))}
          </CardContent>
        ) : filtered.length === 0 ? (
          <CardContent className="p-6">
            <EmptyState
              icon={Users}
              title="No matching visits"
              description="Adjust your search query or filters, or verify that the demo seed is loaded."
            />
          </CardContent>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Visit</TableHead>
                <TableHead>Customer</TableHead>
                <TableHead>Appliance</TableHead>
                <TableHead>Technician</TableHead>
                <TableHead>Slot</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Flags</TableHead>
                <TableHead className="text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {filtered.map((visit) => (
                <TableRow key={visit.visit_id}>
                  <TableCell className="font-mono font-semibold text-indigo-700">
                    {visit.visit_id}
                  </TableCell>
                  <TableCell>
                    <p className="font-medium text-slate-900">{visit.customer_name || visit.customer_id}</p>
                    <p className="text-[11px] font-mono text-slate-500">
                      {visit.phone || visit.customer_phone || visit.customer_id}
                    </p>
                  </TableCell>
                  <TableCell>{formatAppliance(visit.appliance_type)}</TableCell>
                  <TableCell>
                    <span className="font-medium text-slate-800">
                      {visit.technician_name || visit.technician_id || 'Unassigned'}
                    </span>
                    {visit.technician_id && visit.technician_name && (
                      <p className="text-[10px] font-mono text-slate-500">{visit.technician_id}</p>
                    )}
                  </TableCell>
                  <TableCell className="font-mono text-slate-700 whitespace-nowrap">
                    {visit.scheduled_slot || visit.time_slot || '—'}
                  </TableCell>
                  <TableCell>
                    <StatusBadge status={visit.confirmation_status} />
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-1">
                      {visit.do_not_call && <Badge tone="violet">DNC</Badge>}
                      {visit.language && (
                        <Badge tone="slate" className="uppercase font-mono">
                          {visit.language}
                        </Badge>
                      )}
                    </div>
                  </TableCell>
                  <TableCell className="text-right whitespace-nowrap">
                    <div className="inline-flex items-center gap-1.5">
                      <Button variant="outline" size="xs" onClick={() => void openDetail(visit)}>
                        <Eye className="h-3 w-3" />
                        Details
                      </Button>
                      <Link to={`/simulator?visitId=${encodeURIComponent(visit.visit_id)}`}>
                        <Button variant="ghost" size="xs">
                          <PhoneCall className="h-3 w-3" />
                          Call
                        </Button>
                      </Link>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>

      {/* Visit Detail Modal */}
      <Dialog
        open={!!selected}
        onClose={() => setSelected(null)}
        title={selected ? `${selected.visit_id} · ${selected.customer_name || selected.customer_id}` : 'Visit Details'}
        description={selected ? `Customer ID ${selected.customer_id} · Scheduled ${selected.scheduled_date || 'tomorrow'}` : undefined}
        maxWidthClass="max-w-2xl"
      >
        {selected && (
          <div className="space-y-4 text-xs">
            {detailError && <ErrorBanner title="Partial detail" message={detailError} />}

            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 rounded-lg border border-slate-200 bg-slate-50/70 p-3.5">
              <div>
                <p className="text-[10px] font-semibold uppercase text-slate-400">Status</p>
                <div className="mt-1">
                  <StatusBadge status={selected.confirmation_status} />
                </div>
              </div>
              <div>
                <p className="text-[10px] font-semibold uppercase text-slate-400">Appliance</p>
                <p className="mt-1 font-medium text-slate-800">{formatAppliance(selected.appliance_type)}</p>
              </div>
              <div>
                <p className="text-[10px] font-semibold uppercase text-slate-400">Time Slot</p>
                <p className="mt-1 font-mono font-medium text-slate-800">
                  {selected.scheduled_slot || selected.time_slot || '—'}
                </p>
              </div>
              <div>
                <p className="text-[10px] font-semibold uppercase text-slate-400">Technician</p>
                <p className="mt-1 font-medium text-slate-800">
                  {selected.technician_name || selected.technician_id || 'Unassigned'}
                </p>
              </div>
              <div>
                <p className="text-[10px] font-semibold uppercase text-slate-400">Phone (Fictional)</p>
                <p className="mt-1 font-mono text-slate-800">
                  {selected.phone || selected.customer_phone || selected.customer?.phone || '—'}
                </p>
              </div>
              <div>
                <p className="text-[10px] font-semibold uppercase text-slate-400">Do Not Call</p>
                <p className="mt-1 font-medium text-slate-800">
                  {selected.do_not_call || selected.customer?.do_not_call ? (
                    <Badge tone="violet">Opted Out (DNC)</Badge>
                  ) : (
                    'Allowed'
                  )}
                </p>
              </div>
              <div className="col-span-2 sm:col-span-3">
                <p className="text-[10px] font-semibold uppercase text-slate-400">Landmark / Address</p>
                <p className="mt-1 text-slate-700">
                  {selected.landmark || selected.customer?.landmark || selected.address || selected.customer?.address || 'Not recorded'}
                </p>
              </div>
              {selected.decision_reason && (
                <div className="col-span-2 sm:col-span-3">
                  <p className="text-[10px] font-semibold uppercase text-slate-400">Latest Decision Reason</p>
                  <p className="mt-1 text-slate-800">{selected.decision_reason}</p>
                </div>
              )}
            </div>

            {detailLoading ? (
              <Skeleton className="h-24 w-full" />
            ) : (
              <>
                <div className="space-y-2">
                  <h4 className="font-semibold text-slate-900">Call Attempts</h4>
                  {(selected.call_attempts || selected.attempts || []).length === 0 ? (
                    <p className="text-slate-500">No simulated call attempts recorded for this visit.</p>
                  ) : (
                    <div className="space-y-1.5">
                      {(selected.call_attempts || selected.attempts || []).map((att, idx) => (
                        <div
                          key={idx}
                          className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2"
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            <StatusBadge status={String(att.outcome || att.status || 'recorded')} />
                            <span className="text-slate-700 truncate">
                              {String(att.summary || att.notes || att.channel || 'Attempt')}
                            </span>
                          </div>
                          <span className="font-mono text-[10px] text-slate-400 shrink-0">
                            {formatTimestamp(String(att.timestamp || att.created_at || ''))}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="space-y-2">
                  <h4 className="font-semibold text-slate-900">Conversation Transcript History</h4>
                  {(selected.transcripts || []).length === 0 ? (
                    <p className="text-slate-500">No transcripts stored yet.</p>
                  ) : (
                    <JsonViewer title="transcripts" data={selected.transcripts} maxHeightClass="max-h-56" />
                  )}
                </div>
              </>
            )}

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <Link to={`/simulator?visitId=${encodeURIComponent(selected.visit_id)}`}>
                <Button variant="primary" size="sm">
                  <PhoneCall className="h-3.5 w-3.5" />
                  Open in Call Simulator
                </Button>
              </Link>
              <Button variant="outline" size="sm" onClick={() => setSelected(null)}>
                Close
              </Button>
            </div>
          </div>
        )}
      </Dialog>
    </div>
  );
}
