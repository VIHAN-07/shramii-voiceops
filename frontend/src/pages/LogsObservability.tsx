import * as React from 'react';
import { Activity, Database, ExternalLink, RefreshCw } from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
  type TabOption,
} from '@/components/ui';
import { EmptyState } from '@/components/shared/EmptyState';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { JsonViewer } from '@/components/shared/JsonViewer';
import { PageHeader } from '@/components/shared/PageHeader';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { api } from '@/services/api';
import type { LogEntry, MongoDemoResponse, SqlDemoResponse } from '@/types/api';
import { formatTimestamp, safeExternalUrl } from '@/lib/utils';

type LogTab = 'calls' | 'transcripts' | 'extractions' | 'decisions' | 'errors' | 'sql-demo' | 'mongo-demo';

const TAB_OPTIONS: TabOption<LogTab>[] = [
  { id: 'calls', label: 'Call Attempts' },
  { id: 'transcripts', label: 'Transcripts' },
  { id: 'extractions', label: 'Extracted JSON' },
  { id: 'decisions', label: 'Decision Logs' },
  { id: 'errors', label: 'Errors' },
  { id: 'sql-demo', label: 'SQL Demo Query' },
  { id: 'mongo-demo', label: 'MongoDB Human-Review Query' },
];

export default function LogsObservability() {
  const [activeTab, setActiveTab] = React.useState<LogTab>('calls');
  const [entries, setEntries] = React.useState<LogEntry[]>([]);
  const [sqlDemo, setSqlDemo] = React.useState<SqlDemoResponse | null>(null);
  const [mongoDemo, setMongoDemo] = React.useState<MongoDemoResponse | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const loadTab = React.useCallback(async (tab: LogTab) => {
    setLoading(true);
    setError(null);
    try {
      if (tab === 'sql-demo') {
        const res = await api.getSqlDemo();
        setSqlDemo(res);
      } else if (tab === 'mongo-demo') {
        const res = await api.getMongoDemo();
        setMongoDemo(res);
      } else {
        const list = await api.getLogs(tab);
        setEntries(list);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to load ${tab}`);
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadTab(activeTab);
  }, [activeTab, loadTab]);

  const sqlColumns = React.useMemo(() => {
    if (!sqlDemo) return [];
    if (sqlDemo.columns && sqlDemo.columns.length > 0) return sqlDemo.columns;
    if (sqlDemo.rows && sqlDemo.rows.length > 0) return Object.keys(sqlDemo.rows[0]);
    return [];
  }, [sqlDemo]);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Logs & Observability"
        description="Unified audit trail across PostgreSQL, MongoDB, and LangSmith traces — including live SQL and MongoDB demonstration queries."
        actions={
          <Button variant="outline" onClick={() => void loadTab(activeTab)} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </Button>
        }
      />

      <Tabs options={TAB_OPTIONS} value={activeTab} onChange={setActiveTab} />

      {error && <ErrorBanner message={error} onRetry={() => void loadTab(activeTab)} />}

      {/* SQL Demo Tab */}
      {activeTab === 'sql-demo' && (
        <div className="space-y-4">
          {loading && !sqlDemo ? (
            <Skeleton className="h-64 w-full" />
          ) : !sqlDemo ? (
            <EmptyState
              icon={Database}
              title="No SQL demo payload returned"
              description="Check GET /api/v1/logs/sql-demo on the backend."
            />
          ) : (
            <>
              <Card>
                <CardHeader className="p-4">
                  <CardTitle>PostgreSQL Query — Tomorrow&apos;s Schedule by Technician</CardTitle>
                  <CardDescription>
                    {sqlDemo.description || 'Executed live against PostgreSQL via GET /api/v1/logs/sql-demo'}
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-4 pt-2">
                  <JsonViewer
                    title="SQL"
                    data={sqlDemo.sql || sqlDemo.query || ''}
                    maxHeightClass="max-h-56"
                  />
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="p-4 flex flex-row items-center justify-between">
                  <CardTitle>Result Rows ({sqlDemo.row_count ?? sqlDemo.rows.length})</CardTitle>
                  {sqlDemo.executed_at && (
                    <span className="font-mono text-[11px] text-slate-400">
                      {formatTimestamp(sqlDemo.executed_at)}
                    </span>
                  )}
                </CardHeader>
                {sqlDemo.rows.length === 0 ? (
                  <CardContent className="p-5">
                    <EmptyState title="0 rows returned" description="No rows matched tomorrow's schedule query." />
                  </CardContent>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        {sqlColumns.map((col) => (
                          <TableHead key={col}>{col}</TableHead>
                        ))}
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {sqlDemo.rows.map((row, rIdx) => (
                        <TableRow key={rIdx}>
                          {sqlColumns.map((col) => (
                            <TableCell key={col} className="font-mono text-[11px]">
                              {row[col] === null || row[col] === undefined
                                ? '—'
                                : typeof row[col] === 'object'
                                  ? JSON.stringify(row[col])
                                  : String(row[col])}
                            </TableCell>
                          ))}
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </Card>
            </>
          )}
        </div>
      )}

      {/* MongoDB Demo Tab */}
      {activeTab === 'mongo-demo' && (
        <div className="space-y-4">
          {loading && !mongoDemo ? (
            <Skeleton className="h-64 w-full" />
          ) : !mongoDemo ? (
            <EmptyState
              icon={Database}
              title="No MongoDB demo payload returned"
              description="Check GET /api/v1/logs/mongo-demo on the backend."
            />
          ) : (
            <>
              <Card>
                <CardHeader className="p-4">
                  <CardTitle>
                    MongoDB Human-Review Query
                    {mongoDemo.collection ? ` · ${mongoDemo.collection}` : ''}
                  </CardTitle>
                  <CardDescription>
                    {mongoDemo.description || 'Live query returning escalated / human-review documents from MongoDB.'}
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-4 pt-2">
                  <JsonViewer
                    title="Filter / Aggregation Pipeline"
                    data={mongoDemo.pipeline ?? mongoDemo.filter ?? mongoDemo.query ?? {}}
                    maxHeightClass="max-h-56"
                  />
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="p-4">
                  <CardTitle>Matching Documents ({mongoDemo.count ?? mongoDemo.documents.length})</CardTitle>
                </CardHeader>
                <CardContent className="p-4 pt-2">
                  {mongoDemo.documents.length === 0 ? (
                    <EmptyState
                      title="No matching MongoDB documents"
                      description="Trigger a human review escalation (e.g. burning smell or repair cost) to populate this query."
                    />
                  ) : (
                    <JsonViewer
                      title="documents"
                      data={mongoDemo.documents}
                      maxHeightClass="max-h-[480px]"
                    />
                  )}
                </CardContent>
              </Card>
            </>
          )}
        </div>
      )}

      {/* Standard Log Streams */}
      {activeTab !== 'sql-demo' && activeTab !== 'mongo-demo' && (
        <Card>
          <CardHeader className="p-4">
            <CardTitle>
              {TAB_OPTIONS.find((t) => t.id === activeTab)?.label} ({entries.length})
            </CardTitle>
            <CardDescription>Live records fetched from GET /api/v1/logs/{activeTab}</CardDescription>
          </CardHeader>
          <CardContent className="p-4 pt-2 space-y-3">
            {loading && entries.length === 0 ? (
              Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-16 w-full" />)
            ) : entries.length === 0 ? (
              <EmptyState
                icon={Activity}
                title={`No ${activeTab} recorded yet`}
                description="Run a simulated call or confirmation campaign to generate live observability records."
              />
            ) : (
              entries.map((entry, idx) => {
                const traceId = typeof entry.trace_id === 'string' ? entry.trace_id : null;
                const traceHref = safeExternalUrl(
                  typeof entry.trace_url === 'string' ? entry.trace_url : null
                );
                const status =
                  typeof entry.status === 'string'
                    ? entry.status
                    : typeof entry.outcome === 'string'
                      ? entry.outcome
                      : null;
                const visitId = typeof entry.visit_id === 'string' ? entry.visit_id : null;
                const sessionId = typeof entry.session_id === 'string' ? entry.session_id : null;
                const timestamp =
                  typeof entry.timestamp === 'string'
                    ? entry.timestamp
                    : typeof entry.created_at === 'string'
                      ? entry.created_at
                      : null;
                const summary =
                  (typeof entry.summary === 'string' && entry.summary) ||
                  (typeof entry.decision_reason === 'string' && entry.decision_reason) ||
                  (typeof entry.message === 'string' && entry.message) ||
                  (typeof entry.error === 'string' && entry.error) ||
                  '';

                return (
                  <div
                    key={String(entry.id ?? entry._id ?? idx)}
                    className="rounded-xl border border-slate-200 bg-slate-50/50 p-3.5 space-y-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        {status && <StatusBadge status={status} />}
                        {visitId && (
                          <Badge tone="indigo" className="font-mono">
                            {visitId}
                          </Badge>
                        )}
                        {sessionId && (
                          <span className="font-mono text-[11px] text-slate-500">{sessionId}</span>
                        )}
                        {traceId && (
                          <span className="font-mono text-[10px] rounded bg-white border border-slate-200 px-1.5 py-0.5 text-slate-600">
                            trace: {traceId.slice(0, 12)}
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-3 text-[11px]">
                        {traceHref && (
                          <a
                            href={traceHref}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 font-medium text-indigo-600 hover:underline"
                          >
                            LangSmith
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                        {timestamp && (
                          <span className="font-mono text-slate-400">{formatTimestamp(timestamp)}</span>
                        )}
                      </div>
                    </div>
                    {summary && <p className="text-xs text-slate-700">{summary}</p>}
                    <details className="group">
                      <summary className="cursor-pointer text-[11px] font-medium text-slate-500 hover:text-slate-800 select-none">
                        Inspect raw JSON payload
                      </summary>
                      <div className="mt-2">
                        <JsonViewer title={activeTab} data={entry} maxHeightClass="max-h-64" />
                      </div>
                    </details>
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
