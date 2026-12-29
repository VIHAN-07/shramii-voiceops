import * as React from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FlaskConical,
  Play,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Skeleton,
} from '@/components/ui';
import { EmptyState } from '@/components/shared/EmptyState';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { JsonViewer } from '@/components/shared/JsonViewer';
import { PageHeader } from '@/components/shared/PageHeader';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { api } from '@/services/api';
import type { TestCaseMeta, TestCaseRunResult } from '@/types/api';
import { extractArray, safeExternalUrl } from '@/lib/utils';

export default function TestLab() {
  const [cases, setCases] = React.useState<TestCaseMeta[]>([]);
  const [results, setResults] = React.useState<Record<string, TestCaseRunResult>>({});
  const [expanded, setExpanded] = React.useState<Record<string, boolean>>({});
  const [loading, setLoading] = React.useState(true);
  const [runningId, setRunningId] = React.useState<string | null>(null);
  const [runningAll, setRunningAll] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const loadCases = React.useCallback(async () => {
    setLoading(true);
    try {
      const list = await api.getTestCases();
      setCases(list);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load test lab cases');
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadCases();
  }, [loadCases]);

  const handleRunCase = async (caseId: string) => {
    setRunningId(caseId);
    setError(null);
    try {
      const res = await api.runTestCase(caseId);
      setResults((prev) => ({ ...prev, [caseId]: res }));
      setExpanded((prev) => ({ ...prev, [caseId]: true }));
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to run test ${caseId}`);
    } finally {
      setRunningId(null);
    }
  };

  const handleRunAll = async () => {
    setRunningAll(true);
    setError(null);
    try {
      const payload = await api.runAllTests();
      const list = extractArray<TestCaseRunResult>(payload, ['results', 'cases', 'tests', 'items']);
      if (list.length > 0) {
        const next: Record<string, TestCaseRunResult> = {};
        list.forEach((r) => {
          if (r.case_id) next[r.case_id] = r;
        });
        setResults((prev) => ({ ...prev, ...next }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to execute all mandatory tests');
    } finally {
      setRunningAll(false);
    }
  };

  const passedCount = Object.values(results).filter((r) => r.passed).length;
  const failedCount = Object.values(results).filter((r) => !r.passed).length;
  const ranCount = Object.keys(results).length;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Test Lab"
        description="Execute the 8 mandatory assignment test scenarios (plus any bonus backend cases) with live LangGraph routes, extracted JSON, and DB assertion checks."
        actions={
          <>
            <Button variant="primary" onClick={handleRunAll} disabled={runningAll || !!runningId || cases.length === 0}>
              <Play className="h-3.5 w-3.5" />
              {runningAll ? 'Running All Tests…' : 'Run All 8 Mandatory Tests'}
            </Button>
            <Button variant="outline" onClick={() => void loadCases()} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          </>
        }
      />

      {/* Isolation notice */}
      <div className="flex items-start gap-2.5 rounded-xl border border-indigo-200 bg-indigo-50/70 px-4 py-3 text-xs text-indigo-950">
        <ShieldCheck className="h-4 w-4 text-indigo-600 shrink-0 mt-0.5" />
        <p>
          <strong>Isolated Fixture Execution:</strong> All Test Lab runs execute against isolated test
          fixtures and roll back / clean up without corrupting your main demo schedule (10 visits, 3
          technicians, 4 waiting-list customers).
        </p>
      </div>

      {error && <ErrorBanner message={error} onRetry={() => void loadCases()} />}

      {/* Summary bar */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <Card className="p-3.5">
          <p className="text-[11px] font-medium text-slate-500">Loaded Cases</p>
          <p className="mt-1 text-xl font-semibold text-slate-900 tabular-nums">{cases.length}</p>
        </Card>
        <Card className="p-3.5">
          <p className="text-[11px] font-medium text-slate-500">Executed</p>
          <p className="mt-1 text-xl font-semibold text-indigo-700 tabular-nums">{ranCount}</p>
        </Card>
        <Card className="p-3.5">
          <p className="text-[11px] font-medium text-slate-500">Passed</p>
          <p className="mt-1 text-xl font-semibold text-emerald-700 tabular-nums">{passedCount}</p>
        </Card>
        <Card className="p-3.5">
          <p className="text-[11px] font-medium text-slate-500">Failed</p>
          <p className="mt-1 text-xl font-semibold text-rose-700 tabular-nums">{failedCount}</p>
        </Card>
      </div>

      {/* Test Cases */}
      {loading && cases.length === 0 ? (
        <div className="space-y-3">
          {Array.from({ length: 5 }).map((_, i) => (
            <Skeleton key={i} className="h-24 w-full" />
          ))}
        </div>
      ) : cases.length === 0 ? (
        <EmptyState
          icon={FlaskConical}
          title="No test cases returned"
          description="Verify that GET /api/v1/test-lab/cases returns the 8 mandatory assignment scenarios."
        />
      ) : (
        <div className="space-y-3">
          {cases.map((tc, idx) => {
            const res = results[tc.case_id];
            const isOpen = !!expanded[tc.case_id];
            const isRunning = runningId === tc.case_id;
            const mandatory = tc.is_mandatory ?? tc.mandatory ?? idx < 8;
            const turns = res?.turns || res?.conversation_turns || [];
            const extracted = res?.extracted_json || res?.extracted_details || null;
            const traceHref = safeExternalUrl(res?.trace_url);
            const routeStr = Array.isArray(res?.graph_route)
              ? res.graph_route.join(' → ')
              : res?.graph_route || '';

            return (
              <Card key={tc.case_id} className="overflow-hidden">
                <CardHeader className="p-4 flex flex-col sm:flex-row sm:items-start justify-between gap-3 border-b-0">
                  <div className="space-y-1.5 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-indigo-700">
                        {tc.case_id}
                      </span>
                      <Badge tone={mandatory ? 'indigo' : 'slate'}>
                        {mandatory ? 'Mandatory' : 'Bonus'}
                      </Badge>
                      {res ? (
                        <StatusBadge status={res.passed ? 'pass' : 'fail'} />
                      ) : (
                        <StatusBadge status="not_run" />
                      )}
                      {typeof res?.duration_ms === 'number' && (
                        <span className="font-mono text-[10px] text-slate-400 tabular-nums">
                          {res.duration_ms}ms
                        </span>
                      )}
                    </div>
                    <CardTitle className="text-sm">
                      {tc.title || tc.name || tc.case_id}
                    </CardTitle>
                    <p className="text-xs text-slate-600 leading-relaxed">
                      {tc.description || tc.scenario || ''}
                    </p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <Button
                      variant="primary"
                      size="xs"
                      disabled={isRunning || runningAll}
                      onClick={() => void handleRunCase(tc.case_id)}
                    >
                      <Play className="h-3 w-3" />
                      {isRunning ? 'Running…' : 'Run Test'}
                    </Button>
                    {res && (
                      <Button
                        variant="ghost"
                        size="xs"
                        onClick={() => setExpanded((prev) => ({ ...prev, [tc.case_id]: !isOpen }))}
                      >
                        {isOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                        Details
                      </Button>
                    )}
                  </div>
                </CardHeader>

                <CardContent className="px-4 pb-4 pt-0 space-y-3 text-xs">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2 border-t border-slate-100">
                    <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5 space-y-0.5">
                      <p className="text-[10px] font-semibold uppercase text-slate-400">Expected Result</p>
                      <p className="text-slate-700 leading-relaxed">
                        {tc.expected_result || tc.expected || res?.expected_result || '—'}
                      </p>
                    </div>
                    <div
                      className={`rounded-lg border p-2.5 space-y-0.5 ${
                        res
                          ? res.passed
                            ? 'bg-emerald-50/70 border-emerald-200 text-emerald-950'
                            : 'bg-rose-50/70 border-rose-200 text-rose-950'
                          : 'bg-slate-50/60 border-slate-200 border-dashed text-slate-500'
                      }`}
                    >
                      <p className="text-[10px] font-semibold uppercase opacity-70">Actual Result</p>
                      <p className="leading-relaxed">
                        {res ? res.actual_result || res.summary || res.error || (res.passed ? 'Passed all assertions' : 'Failed assertion') : 'Not executed yet'}
                      </p>
                    </div>
                  </div>

                  {res && isOpen && (
                    <div className="space-y-3 pt-2">
                      {routeStr && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                          <p className="text-[10px] font-semibold uppercase text-slate-400 mb-1">Graph Route</p>
                          <p className="font-mono text-[11px] text-indigo-700 break-words">{routeStr}</p>
                        </div>
                      )}

                      {traceHref && (
                        <a
                          href={traceHref}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:underline"
                        >
                          Open LangSmith Trace
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                      )}

                      {res.db_assertions && res.db_assertions.length > 0 && (
                        <div className="space-y-1.5">
                          <p className="text-[11px] font-semibold text-slate-800">DB Assertions</p>
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                            {res.db_assertions.map((a, aIdx) => (
                              <div
                                key={aIdx}
                                className="flex items-start gap-2 rounded-lg border border-slate-200 bg-white p-2.5"
                              >
                                {a.passed ? (
                                  <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
                                ) : (
                                  <XCircle className="h-4 w-4 text-rose-600 shrink-0 mt-0.5" />
                                )}
                                <div className="min-w-0">
                                  <p className="font-medium text-slate-800">{a.name || a.assertion || `Assertion ${aIdx + 1}`}</p>
                                  {a.detail && <p className="text-[11px] text-slate-500">{a.detail}</p>}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
                        <JsonViewer
                          title="Conversation Turns"
                          data={turns.length > 0 ? turns : null}
                          emptyText="No conversation turns returned."
                          maxHeightClass="max-h-56"
                        />
                        <JsonViewer
                          title="Extracted JSON"
                          data={extracted}
                          emptyText="No extracted JSON returned."
                          maxHeightClass="max-h-56"
                        />
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
