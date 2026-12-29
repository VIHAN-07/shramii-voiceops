import * as React from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  CalendarCheck2,
  CalendarClock,
  CheckCircle2,
  Clock3,
  ExternalLink,
  ListChecks,
  PhoneOff,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Dialog,
  Input,
  Select,
  Skeleton,
} from '@/components/ui';
import { EmptyState } from '@/components/shared/EmptyState';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { PageHeader } from '@/components/shared/PageHeader';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { useHealth } from '@/hooks/useHealth';
import { api } from '@/services/api';
import type { CampaignResult, DashboardMetrics } from '@/types/api';
import { formatLabel, formatTimestamp, safeExternalUrl, toNumber } from '@/lib/utils';

const OUTCOME_COLORS = [
  '#4f46e5', // indigo-600
  '#059669', // emerald-600
  '#e11d48', // rose-600
  '#d97706', // amber-600
  '#0284c7', // sky-600
  '#7c3aed', // violet-600
  '#64748b', // slate-500
];

interface KpiCardProps {
  label: string;
  value: number;
  icon: React.ComponentType<{ className?: string }>;
  accentClass: string;
  to?: string;
}

function KpiCard({ label, value, icon: Icon, accentClass, to }: KpiCardProps) {
  const inner = (
    <Card className="p-4 transition-colors duration-150 hover:border-slate-300 h-full">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-xs font-medium text-slate-500 truncate">{label}</p>
          <p className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-900 tabular-nums">
            {value}
          </p>
        </div>
        <div className={`flex h-8 w-8 items-center justify-center rounded-lg border shrink-0 ${accentClass}`}>
          <Icon className="h-4 w-4" />
        </div>
      </div>
    </Card>
  );

  return to ? <Link to={to} className="block rounded-xl focus-visible:ring-2 focus-visible:ring-indigo-500">{inner}</Link> : inner;
}

export default function Dashboard() {
  const { refresh: refreshHealth } = useHealth();
  const [metrics, setMetrics] = React.useState<DashboardMetrics | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  // Campaign state
  const [scenario, setScenario] = React.useState<'realistic_mix' | 'confirm_all_eligible' | 'dry_run'>(
    'realistic_mix'
  );
  const [campaignRunning, setCampaignRunning] = React.useState(false);
  const [campaignResult, setCampaignResult] = React.useState<CampaignResult | null>(null);
  const [campaignError, setCampaignError] = React.useState<string | null>(null);

  // Reset modal state
  const [resetOpen, setResetOpen] = React.useState(false);
  const [resetInput, setResetInput] = React.useState('');
  const [resetting, setResetting] = React.useState(false);
  const [resetMessage, setResetMessage] = React.useState<string | null>(null);
  const [resetError, setResetError] = React.useState<string | null>(null);

  const loadMetrics = React.useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getDashboardMetrics();
      setMetrics(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load dashboard metrics');
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadMetrics();
  }, [loadMetrics]);

  const handleRunCampaign = async () => {
    setCampaignRunning(true);
    setCampaignError(null);
    setCampaignResult(null);
    try {
      const res = await api.runCampaign({ scenario });
      setCampaignResult(res);
      await loadMetrics();
      await refreshHealth();
    } catch (err) {
      setCampaignError(err instanceof Error ? err.message : 'Campaign execution failed');
    } finally {
      setCampaignRunning(false);
    }
  };

  const handleResetDemo = async () => {
    if (resetInput.trim() !== 'RESET_DEMO_DATA') return;
    setResetting(true);
    setResetError(null);
    try {
      await api.resetDemoData();
      setResetOpen(false);
      setResetInput('');
      setCampaignResult(null);
      setResetMessage('Demo dataset reset to its initial seeded state (10 visits, 3 technicians, 4 waiting-list entries).');
      await loadMetrics();
      await refreshHealth();
    } catch (err) {
      setResetError(err instanceof Error ? err.message : 'Failed to reset demo data');
    } finally {
      setResetting(false);
    }
  };

  const utilizationData = React.useMemo(() => {
    if (!metrics?.technician_utilization) return [];
    return metrics.technician_utilization.map((item) => {
      const booked = toNumber(item.booked_slots ?? item.booked, 0);
      const total = toNumber(item.total_slots ?? item.total, 4);
      const available = toNumber(item.available_slots ?? item.available, Math.max(0, total - booked));
      return {
        name: item.technician_name || item.technician_id,
        id: item.technician_id,
        Booked: booked,
        Available: available,
        utilizationPct: item.utilization_pct ?? (total > 0 ? Math.round((booked / total) * 100) : 0),
      };
    });
  }, [metrics]);

  const outcomeData = React.useMemo(() => {
    if (!metrics?.call_outcomes) return [];
    return metrics.call_outcomes
      .map((item) => ({
        name: formatLabel(item.label || item.outcome || item.name || 'unknown'),
        value: toNumber(item.count, 0),
      }))
      .filter((d) => d.value > 0);
  }, [metrics]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Operations Dashboard"
        description={
          metrics?.tomorrow_date
            ? `Real-time dispatch overview for tomorrow (${metrics.tomorrow_date}, IST) from PostgreSQL and MongoDB.`
            : 'Real-time dispatch overview backed by live FastAPI, PostgreSQL, and MongoDB metrics.'
        }
        actions={
          <>
            <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
              <Select
                aria-label="Campaign scenario"
                value={scenario}
                onChange={(e) =>
                  setScenario(e.target.value as 'realistic_mix' | 'confirm_all_eligible' | 'dry_run')
                }
                disabled={campaignRunning}
                className="w-full min-w-[210px] sm:w-auto"
              >
                <option value="realistic_mix">Scenario: realistic_mix</option>
                <option value="confirm_all_eligible">Scenario: confirm_all_eligible</option>
                <option value="dry_run">Scenario: dry_run</option>
              </Select>
              <Button
                variant="primary"
                onClick={handleRunCampaign}
                disabled={campaignRunning}
                className="w-full justify-center sm:w-auto"
              >
                <Play className="h-3.5 w-3.5 shrink-0" />
                {campaignRunning ? (
                  'Running…'
                ) : (
                  <>
                    <span className="sm:hidden">Run Campaign</span>
                    <span className="hidden sm:inline">Run Tomorrow&apos;s Confirmation Campaign</span>
                  </>
                )}
              </Button>
            </div>
            <Button variant="outline" onClick={() => void loadMetrics()} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setResetInput('');
                setResetError(null);
                setResetOpen(true);
              }}
              className="text-rose-700 border-rose-200 hover:bg-rose-50 hover:text-rose-800"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset Demo Data
            </Button>
          </>
        }
      />

      {error && <ErrorBanner message={error} onRetry={() => void loadMetrics()} />}
      {campaignError && (
        <ErrorBanner title="Campaign run failed" message={campaignError} onRetry={handleRunCampaign} />
      )}

      {resetMessage && (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
            <span>{resetMessage}</span>
          </div>
          <button
            type="button"
            onClick={() => setResetMessage(null)}
            className="text-emerald-700 hover:underline font-medium"
          >
            Dismiss
          </button>
        </div>
      )}

      {campaignResult && (
        <Card className="border-indigo-200 bg-indigo-50/40">
          <CardContent className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <Badge tone="indigo">Campaign Complete</Badge>
                <span className="text-xs font-mono text-slate-600">
                  scenario={campaignResult.scenario || scenario}
                </span>
              </div>
              <p className="text-xs text-slate-700">
                {campaignResult.summary ||
                  `Processed ${campaignResult.processed ?? campaignResult.total_processed ?? 0} visits. Skipped DNC: ${campaignResult.skipped_dnc ?? 0}.`}
              </p>
              <div className="flex flex-wrap gap-2 pt-1 text-[11px] font-medium text-slate-700">
                {typeof campaignResult.confirmed === 'number' && (
                  <span className="rounded-md bg-white border border-slate-200 px-2 py-0.5">
                    Confirmed: {campaignResult.confirmed}
                  </span>
                )}
                {typeof campaignResult.cancelled === 'number' && (
                  <span className="rounded-md bg-white border border-slate-200 px-2 py-0.5">
                    Cancelled: {campaignResult.cancelled}
                  </span>
                )}
                {typeof campaignResult.pending_followup === 'number' && (
                  <span className="rounded-md bg-white border border-slate-200 px-2 py-0.5">
                    Pending Follow-up: {campaignResult.pending_followup}
                  </span>
                )}
                {typeof campaignResult.human_review === 'number' && (
                  <span className="rounded-md bg-white border border-slate-200 px-2 py-0.5">
                    Human Review: {campaignResult.human_review}
                  </span>
                )}
                {typeof campaignResult.skipped_dnc === 'number' && (
                  <span className="rounded-md bg-violet-50 border border-violet-200 text-violet-700 px-2 py-0.5">
                    Skipped DNC: {campaignResult.skipped_dnc}
                  </span>
                )}
              </div>
            </div>
            <Button variant="outline" size="sm" onClick={() => setCampaignResult(null)} className="bg-white shrink-0">
              Dismiss
            </Button>
          </CardContent>
        </Card>
      )}

      {/* 8 KPI Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 sm:gap-4">
        {loading && !metrics ? (
          Array.from({ length: 8 }).map((_, i) => (
            <Card key={i} className="p-4 space-y-2">
              <Skeleton className="h-3 w-24" />
              <Skeleton className="h-7 w-14" />
            </Card>
          ))
        ) : metrics ? (
          <>
            <KpiCard
              label="Total Scheduled"
              value={toNumber(metrics.total_scheduled)}
              icon={CalendarCheck2}
              accentClass="bg-slate-50 border-slate-200 text-slate-600"
              to="/visits"
            />
            <KpiCard
              label="Confirmed"
              value={toNumber(metrics.confirmed)}
              icon={CheckCircle2}
              accentClass="bg-emerald-50 border-emerald-200 text-emerald-600"
              to="/visits?status=confirmed"
            />
            <KpiCard
              label="Cancelled"
              value={toNumber(metrics.cancelled)}
              icon={XCircle}
              accentClass="bg-rose-50 border-rose-200 text-rose-600"
              to="/visits?status=cancelled"
            />
            <KpiCard
              label="Pending"
              value={toNumber(metrics.pending)}
              icon={Clock3}
              accentClass="bg-amber-50 border-amber-200 text-amber-600"
              to="/visits?status=pending_followup"
            />
            <KpiCard
              label="Available Slots"
              value={toNumber(metrics.available_slots)}
              icon={CalendarClock}
              accentClass="bg-indigo-50 border-indigo-200 text-indigo-600"
              to="/schedule"
            />
            <KpiCard
              label="Waiting List"
              value={toNumber(metrics.waiting_list)}
              icon={ListChecks}
              accentClass="bg-sky-50 border-sky-200 text-sky-600"
              to="/waiting-list"
            />
            <KpiCard
              label="Human Review"
              value={toNumber(metrics.human_review)}
              icon={ShieldAlert}
              accentClass="bg-amber-50 border-amber-200 text-amber-700"
              to="/human-review"
            />
            <KpiCard
              label="Do Not Call (DNC)"
              value={toNumber(metrics.do_not_call)}
              icon={PhoneOff}
              accentClass="bg-violet-50 border-violet-200 text-violet-600"
              to="/visits?dnc=true"
            />
          </>
        ) : null}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <Card className="lg:col-span-7">
          <CardHeader>
            <CardTitle>Technician Utilization</CardTitle>
            <CardDescription>Booked vs. available 2-hour slots across technicians for tomorrow</CardDescription>
          </CardHeader>
          <CardContent>
            {loading && !metrics ? (
              <Skeleton className="h-64 w-full" />
            ) : utilizationData.length === 0 ? (
              <EmptyState
                title="No technician utilization data"
                description="Run seed or check that the backend /api/v1/dashboard/metrics endpoint returns technician slots."
              />
            ) : (
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={utilizationData} margin={{ top: 8, right: 12, left: -16, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                    <XAxis
                      dataKey="name"
                      tick={{ fill: '#475569', fontSize: 12 }}
                      axisLine={{ stroke: '#cbd5e1' }}
                      tickLine={false}
                    />
                    <YAxis
                      allowDecimals={false}
                      tick={{ fill: '#64748b', fontSize: 12 }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#ffffff',
                        borderColor: '#e2e8f0',
                        borderRadius: '8px',
                        fontSize: '12px',
                        boxShadow: '0 4px 12px rgba(15,23,42,0.08)',
                      }}
                    />
                    <Bar dataKey="Booked" stackId="a" fill="#4f46e5" radius={[0, 0, 0, 0]} maxBarSize={56} />
                    <Bar dataKey="Available" stackId="a" fill="#e2e8f0" radius={[6, 6, 0, 0]} maxBarSize={56} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-5">
          <CardHeader>
            <CardTitle>Call Outcome Distribution</CardTitle>
            <CardDescription>Live breakdown of simulated confirmation outcomes</CardDescription>
          </CardHeader>
          <CardContent>
            {loading && !metrics ? (
              <Skeleton className="h-64 w-full" />
            ) : outcomeData.length === 0 ? (
              <EmptyState
                title="No call outcomes yet"
                description="Start a simulated call or run the confirmation campaign to populate outcome analytics."
                action={
                  <Link to="/simulator">
                    <Button variant="primary" size="sm">Open Call Simulator</Button>
                  </Link>
                }
              />
            ) : (
              <div className="flex flex-col gap-3">
                <div className="h-48 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={outcomeData}
                        dataKey="value"
                        nameKey="name"
                        cx="50%"
                        cy="50%"
                        innerRadius={48}
                        outerRadius={78}
                        paddingAngle={2}
                      >
                        {outcomeData.map((entry, idx) => (
                          <Cell key={entry.name} fill={OUTCOME_COLORS[idx % OUTCOME_COLORS.length]} />
                        ))}
                      </Pie>
                      <Tooltip
                        contentStyle={{
                          backgroundColor: '#ffffff',
                          borderColor: '#e2e8f0',
                          borderRadius: '8px',
                          fontSize: '12px',
                        }}
                      />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
                <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 pt-1">
                  {outcomeData.map((entry, idx) => (
                    <div key={entry.name} className="flex items-center justify-between text-xs gap-2">
                      <span className="inline-flex items-center gap-1.5 text-slate-600 truncate">
                        <span
                          className="h-2 w-2 rounded-full shrink-0"
                          style={{ backgroundColor: OUTCOME_COLORS[idx % OUTCOME_COLORS.length] }}
                        />
                        <span className="truncate">{entry.name}</span>
                      </span>
                      <span className="font-semibold text-slate-900 tabular-nums">{entry.value}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Recent Activity */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <div>
            <CardTitle>Recent Agent Activity</CardTitle>
            <CardDescription>Latest LangGraph transitions, scheduling actions, and escalations</CardDescription>
          </div>
          <Link to="/logs">
            <Button variant="ghost" size="xs">View All Logs</Button>
          </Link>
        </CardHeader>
        <CardContent className="p-0">
          {loading && !metrics ? (
            <div className="p-5 space-y-3">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-10 w-full" />
              ))}
            </div>
          ) : !metrics?.recent_activity || metrics.recent_activity.length === 0 ? (
            <div className="p-5">
              <EmptyState
                title="No recent agent activity"
                description="Activity will appear here once simulated calls, campaigns, or human reviews are executed."
              />
            </div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {metrics.recent_activity.map((event, idx) => {
                const traceHref = safeExternalUrl(event.trace_url);
                return (
                  <li key={String(event.id ?? idx)} className="px-5 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2 hover:bg-slate-50/70 transition-colors">
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        {event.status && <StatusBadge status={event.status} />}
                        {event.node_name && (
                          <span className="font-mono text-[11px] text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                            {event.node_name}
                          </span>
                        )}
                        {event.visit_id && (
                          <span className="font-mono text-[11px] font-medium text-indigo-700">
                            {event.visit_id}
                          </span>
                        )}
                        {event.customer_name && (
                          <span className="text-xs font-medium text-slate-800">{event.customer_name}</span>
                        )}
                      </div>
                      <p className="text-xs text-slate-600 break-words">
                        {event.summary || event.decision_reason || event.message || formatLabel(event.event_type || event.action)}
                      </p>
                    </div>
                    <div className="flex items-center gap-3 shrink-0 text-[11px] text-slate-400">
                      {traceHref && (
                        <a
                          href={traceHref}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-indigo-600 hover:underline font-medium"
                        >
                          Trace
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                      <span className="font-mono tabular-nums">
                        {formatTimestamp(event.timestamp || event.created_at)}
                      </span>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* Reset Demo Data Modal */}
      <Dialog
        open={resetOpen}
        onClose={() => !resetting && setResetOpen(false)}
        title="Reset Fictional Demo Data"
        description="This restores the seeded 10 visits, 3 technicians, and 4 waiting-list customers, and clears demo sessions, escalations, and test logs."
      >
        <div className="space-y-4">
          <div className="flex items-start gap-2.5 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
            <AlertTriangle className="h-4 w-4 text-rose-600 shrink-0 mt-0.5" />
            <p>
              To confirm this destructive reset on demo records, type{' '}
              <code className="font-mono font-semibold text-rose-900">RESET_DEMO_DATA</code> below.
            </p>
          </div>
          <div>
            <label htmlFor="reset-confirm-input" className="block text-xs font-medium text-slate-700 mb-1.5">
              Confirmation phrase
            </label>
            <Input
              id="reset-confirm-input"
              value={resetInput}
              onChange={(e) => setResetInput(e.target.value)}
              placeholder="RESET_DEMO_DATA"
              className="font-mono"
              autoComplete="off"
            />
          </div>
          {resetError && <ErrorBanner title="Reset failed" message={resetError} />}
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" onClick={() => setResetOpen(false)} disabled={resetting}>
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={handleResetDemo}
              disabled={resetting || resetInput.trim() !== 'RESET_DEMO_DATA'}
            >
              {resetting ? 'Resetting…' : 'Confirm Reset'}
            </Button>
          </div>
        </div>
      </Dialog>
    </div>
  );
}
