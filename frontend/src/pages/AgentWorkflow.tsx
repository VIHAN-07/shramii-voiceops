import * as React from 'react';
import { Check, Copy, RefreshCw, ShieldAlert, Workflow } from 'lucide-react';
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
} from '@/components/ui';
import { EmptyState } from '@/components/shared/EmptyState';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { PageHeader } from '@/components/shared/PageHeader';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { api } from '@/services/api';
import type {
  CallSessionResponse,
  GraphEdgeMeta,
  GraphNodeMeta,
  GraphTopologyResponse,
  LogEntry,
  NodeExecutionEvent,
} from '@/types/api';
import { cn, copyToClipboard } from '@/lib/utils';

interface PositionedNode extends GraphNodeMeta {
  x: number;
  y: number;
  layer: number;
}

const NODE_W = 190;
const NODE_H = 66;
const X_GAP = 72;
const Y_GAP = 32;

function computeLayout(nodes: GraphNodeMeta[], edges: GraphEdgeMeta[], entryPoint?: string) {
  if (nodes.length === 0) return { positioned: [] as PositionedNode[], width: 600, height: 260 };

  const nodeIds = new Set(nodes.map((n) => n.id));
  const outgoing = new Map<string, string[]>();
  const indeg = new Map<string, number>();

  nodes.forEach((n) => {
    outgoing.set(n.id, []);
    indeg.set(n.id, 0);
  });

  edges.forEach((e) => {
    if (nodeIds.has(e.source) && nodeIds.has(e.target) && e.source !== e.target) {
      outgoing.get(e.source)?.push(e.target);
      indeg.set(e.target, (indeg.get(e.target) ?? 0) + 1);
    }
  });

  const roots =
    entryPoint && nodeIds.has(entryPoint)
      ? [entryPoint]
      : nodes
          .filter((n) => n.id.toLowerCase() === '__start__' || n.id.toLowerCase() === 'start' || (indeg.get(n.id) ?? 0) === 0)
          .map((n) => n.id);

  if (roots.length === 0) roots.push(nodes[0].id);

  const layers = new Map<string, number>();
  const queue: string[] = [];
  roots.forEach((r) => {
    layers.set(r, 0);
    queue.push(r);
  });

  const visitedCount = new Map<string, number>();
  while (queue.length > 0) {
    const cur = queue.shift()!;
    const curLayer = layers.get(cur) ?? 0;
    const neighbors = outgoing.get(cur) ?? [];
    for (const next of neighbors) {
      const visits = (visitedCount.get(next) ?? 0) + 1;
      if (visits > nodes.length) continue;
      visitedCount.set(next, visits);
      const nextLayer = curLayer + 1;
      if (!layers.has(next) || (nextLayer > (layers.get(next) ?? 0) && nextLayer <= nodes.length)) {
        // Avoid pushing back-edges endlessly for cycles
        if (next.toLowerCase() === '__end__' || next.toLowerCase() === 'end' || !layers.has(next)) {
          layers.set(next, nextLayer);
          queue.push(next);
        }
      }
    }
  }

  // Assign unreached nodes
  nodes.forEach((n) => {
    if (!layers.has(n.id)) layers.set(n.id, 1);
  });

  const grouped = new Map<number, GraphNodeMeta[]>();
  nodes.forEach((n) => {
    const l = layers.get(n.id) ?? 0;
    const arr = grouped.get(l) ?? [];
    arr.push(n);
    grouped.set(l, arr);
  });

  const sortedLayers = Array.from(grouped.keys()).sort((a, b) => a - b);
  const maxPerLayer = Math.max(1, ...Array.from(grouped.values()).map((g) => g.length));
  const totalHeight = Math.max(320, maxPerLayer * (NODE_H + Y_GAP) + 64);
  const totalWidth = Math.max(760, sortedLayers.length * (NODE_W + X_GAP) + 40);

  const positioned: PositionedNode[] = [];
  sortedLayers.forEach((layerIdx, colPos) => {
    const colNodes = grouped.get(layerIdx) ?? [];
    const colHeight = colNodes.length * NODE_H + (colNodes.length - 1) * Y_GAP;
    const startY = (totalHeight - colHeight) / 2;
    colNodes.forEach((node, rowPos) => {
      positioned.push({
        ...node,
        layer: layerIdx,
        x: 32 + colPos * (NODE_W + X_GAP),
        y: startY + rowPos * (NODE_H + Y_GAP),
      });
    });
  });

  return { positioned, width: totalWidth, height: totalHeight };
}

export default function AgentWorkflow() {
  const [topology, setTopology] = React.useState<GraphTopologyResponse | null>(null);
  const [calls, setCalls] = React.useState<LogEntry[]>([]);
  const [selectedSessionId, setSelectedSessionId] = React.useState('');
  const [selectedSession, setSelectedSession] = React.useState<CallSessionResponse | null>(null);
  const [selectedNodeId, setSelectedNodeId] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [copied, setCopied] = React.useState(false);

  const loadGraph = React.useCallback(async () => {
    setLoading(true);
    try {
      const [topo, callLogs] = await Promise.all([
        api.getGraphTopology(),
        api.getLogs('calls').catch(() => [] as LogEntry[]),
      ]);
      setTopology(topo);
      setCalls(callLogs);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load LangGraph topology');
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadGraph();
  }, [loadGraph]);

  React.useEffect(() => {
    if (!selectedSessionId) {
      setSelectedSession(null);
      return;
    }
    let active = true;
    (async () => {
      try {
        const s = await api.getCallSession(selectedSessionId);
        if (active) setSelectedSession(s);
      } catch {
        if (active) setSelectedSession(null);
      }
    })();
    return () => {
      active = false;
    };
  }, [selectedSessionId]);

  const layout = React.useMemo(
    () => computeLayout(topology?.nodes ?? [], topology?.edges ?? [], topology?.entry_point),
    [topology]
  );

  const posMap = React.useMemo(() => {
    const m = new Map<string, PositionedNode>();
    layout.positioned.forEach((p) => m.set(p.id, p));
    return m;
  }, [layout.positioned]);

  const eventsByNode = React.useMemo(() => {
    const m = new Map<string, NodeExecutionEvent>();
    (selectedSession?.node_events ?? []).forEach((ev) => {
      m.set(ev.node_name, ev);
    });
    return m;
  }, [selectedSession]);

  const activeNodeObj = selectedNodeId
    ? topology?.nodes.find((n) => n.id === selectedNodeId) ?? null
    : null;

  const sessionOptions = React.useMemo(() => {
    const seen = new Set<string>();
    const opts: Array<{ id: string; label: string }> = [];
    calls.forEach((c) => {
      const sid = String(c.session_id || '');
      if (sid && !seen.has(sid)) {
        seen.add(sid);
        opts.push({
          id: sid,
          label: `${sid} · ${String(c.visit_id || '')} (${String(c.outcome || c.status || 'run')})`,
        });
      }
    });
    return opts;
  }, [calls]);

  const handleCopyMermaid = async () => {
    if (!topology?.mermaid) return;
    const ok = await copyToClipboard(topology.mermaid);
    if (ok) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Agent Workflow"
        description="Actual LangGraph StateGraph topology retrieved live from GET /api/v1/graph/topology with real run-event overlays (never simulated animations)."
        actions={
          <>
            <Select
              aria-label="Overlay call run"
              value={selectedSessionId}
              onChange={(e) => setSelectedSessionId(e.target.value)}
            >
              <option value="">Topology Only (No Run Overlay)</option>
              {sessionOptions.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </Select>
            <Button variant="outline" onClick={() => void loadGraph()} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          </>
        }
      />

      {error && <ErrorBanner message={error} onRetry={() => void loadGraph()} />}

      {/* Legend */}
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        <Badge tone="emerald">Completed</Badge>
        <Badge tone="indigo">Active / Running</Badge>
        <Badge tone="amber">Interrupted (HITL)</Badge>
        <Badge tone="rose">Error</Badge>
        <Badge tone="slate">Not Visited</Badge>
        <span className="text-slate-400 mx-1">|</span>
        <span className="text-slate-600">Dashed line = conditional edge</span>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        <Card className="xl:col-span-9">
          <CardHeader className="p-4">
            <CardTitle>LangGraph Topology Diagram</CardTitle>
            <CardDescription>
              {selectedSession
                ? `Overlaying real execution events from session ${selectedSession.session_id} (status: ${selectedSession.status})`
                : 'Click any node to inspect metadata, interrupt configuration, and recorded execution details.'}
            </CardDescription>
          </CardHeader>
          <CardContent className="p-4">
            {loading && !topology ? (
              <Skeleton className="h-80 w-full" />
            ) : !topology || topology.nodes.length === 0 ? (
              <EmptyState
                icon={Workflow}
                title="No graph topology returned"
                description="Ensure the backend exposes GET /api/v1/graph/topology from the compiled LangGraph StateGraph."
              />
            ) : (
              <div className="overflow-x-auto rounded-lg border border-slate-200 bg-slate-50/70 p-2">
                <svg
                  viewBox={`0 0 ${layout.width} ${layout.height}`}
                  preserveAspectRatio="xMidYMid meet"
                  className="block h-auto w-full min-w-[640px] max-w-full"
                  role="img"
                  aria-label="LangGraph agent workflow topology"
                >
                  <defs>
                    <marker
                      id="arrow-slate"
                      markerWidth="8"
                      markerHeight="8"
                      refX="7"
                      refY="3"
                      orient="auto"
                    >
                      <path d="M0,0 L0,6 L7,3 z" fill="#94a3b8" />
                    </marker>
                    <marker
                      id="arrow-indigo"
                      markerWidth="8"
                      markerHeight="8"
                      refX="7"
                      refY="3"
                      orient="auto"
                    >
                      <path d="M0,0 L0,6 L7,3 z" fill="#4f46e5" />
                    </marker>
                  </defs>

                  {/* Edges */}
                  {topology.edges.map((edge, idx) => {
                    const src = posMap.get(edge.source);
                    const tgt = posMap.get(edge.target);
                    if (!src || !tgt) return null;

                    const isTaken =
                      eventsByNode.has(edge.source) &&
                      (eventsByNode.get(edge.source)?.route_taken === edge.target ||
                        eventsByNode.has(edge.target));

                    const stroke = isTaken ? '#4f46e5' : '#94a3b8';
                    const marker = isTaken ? 'url(#arrow-indigo)' : 'url(#arrow-slate)';
                    const dash = edge.conditional ? '5 4' : undefined;

                    if (edge.source === edge.target) {
                      const cx = src.x + NODE_W / 2;
                      const cy = src.y;
                      return (
                        <g key={`edge-${idx}`}>
                          <path
                            d={`M ${cx - 24} ${cy} C ${cx - 24} ${cy - 34}, ${cx + 24} ${cy - 34}, ${cx + 24} ${cy}`}
                            fill="none"
                            stroke={stroke}
                            strokeWidth={isTaken ? 2 : 1.4}
                            strokeDasharray={dash}
                            markerEnd={marker}
                          />
                          {edge.label && (
                            <text
                              x={cx}
                              y={cy - 30}
                              textAnchor="middle"
                              className="fill-slate-600 text-[10px] font-mono"
                            >
                              {edge.label}
                            </text>
                          )}
                        </g>
                      );
                    }

                    const forward = tgt.x >= src.x;
                    const x1 = forward ? src.x + NODE_W : src.x;
                    const y1 = src.y + NODE_H / 2;
                    const x2 = forward ? tgt.x : tgt.x + NODE_W;
                    const y2 = tgt.y + NODE_H / 2;
                    const dx = Math.max(40, Math.abs(x2 - x1) * 0.45);
                    const path = forward
                      ? `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
                      : `M ${x1} ${y1} C ${x1 - 30} ${y1 + 65}, ${x2 + 30} ${y2 + 65}, ${x2} ${y2}`;

                    return (
                      <g key={`edge-${idx}`}>
                        <path
                          d={path}
                          fill="none"
                          stroke={stroke}
                          strokeWidth={isTaken ? 2.2 : 1.4}
                          strokeDasharray={dash}
                          markerEnd={marker}
                        />
                        {edge.label && (
                          <text
                            x={(x1 + x2) / 2}
                            y={(y1 + y2) / 2 - (forward ? 6 : -34)}
                            textAnchor="middle"
                            className="fill-slate-500 text-[9px] font-mono"
                          >
                            {edge.label}
                          </text>
                        )}
                      </g>
                    );
                  })}

                  {/* Nodes */}
                  {layout.positioned.map((node) => {
                    const ev = eventsByNode.get(node.id);
                    const isInterrupt =
                      node.is_interrupt || (topology.interrupt_nodes ?? []).includes(node.id);
                    const isSelected = selectedNodeId === node.id;

                    let fill = '#ffffff';
                    let stroke = '#cbd5e1';
                    if (ev?.status === 'completed') {
                      fill = '#ecfdf5';
                      stroke = '#10b981';
                    } else if (ev?.status === 'started') {
                      fill = '#eef2ff';
                      stroke = '#4f46e5';
                    } else if (ev?.status === 'interrupted') {
                      fill = '#fffbeb';
                      stroke = '#d97706';
                    } else if (ev?.status === 'error') {
                      fill = '#fff1f2';
                      stroke = '#e11d48';
                    } else if (isInterrupt) {
                      fill = '#fffbeb';
                      stroke = '#f59e0b';
                    }

                    return (
                      <g
                        key={node.id}
                        transform={`translate(${node.x}, ${node.y})`}
                        onClick={() => setSelectedNodeId(node.id)}
                        className="cursor-pointer"
                      >
                        <rect
                          width={NODE_W}
                          height={NODE_H}
                          rx="10"
                          fill={fill}
                          stroke={isSelected ? '#4f46e5' : stroke}
                          strokeWidth={isSelected ? 2.5 : 1.5}
                        />
                        <text
                          x="12"
                          y="24"
                          className="fill-slate-900 text-[11px] font-semibold font-mono"
                        >
                          {(node.label || node.name || node.id).slice(0, 22)}
                        </text>
                        <text x="12" y="42" className="fill-slate-500 text-[10px]">
                          {isInterrupt ? 'HITL interrupt()' : (node.agent || node.type || 'graph node').slice(0, 24)}
                        </text>
                        {ev && (
                          <text x={NODE_W - 10} y="56" textAnchor="end" className="fill-slate-600 text-[9px] font-mono">
                            {ev.status}
                            {typeof ev.duration_ms === 'number' ? ` · ${ev.duration_ms}ms` : ''}
                          </text>
                        )}
                      </g>
                    );
                  })}
                </svg>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Inspector */}
        <Card className="xl:col-span-3">
          <CardHeader className="p-4">
            <CardTitle>Node Inspector</CardTitle>
            <CardDescription>Click a graph node to view details</CardDescription>
          </CardHeader>
          <CardContent className="p-4 space-y-3 text-xs">
            {!activeNodeObj ? (
              <p className="text-slate-500">
                Select any node in the LangGraph diagram to inspect its agent ownership, edges, interrupt
                behavior, and live run metrics.
              </p>
            ) : (
              <>
                <div className="space-y-1">
                  <p className="font-mono text-sm font-semibold text-indigo-700 break-all">
                    {activeNodeObj.id}
                  </p>
                  <p className="text-slate-600">
                    {activeNodeObj.description || activeNodeObj.agent || 'Compiled LangGraph node.'}
                  </p>
                </div>

                {(activeNodeObj.is_interrupt ||
                  (topology?.interrupt_nodes ?? []).includes(activeNodeObj.id)) && (
                  <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-amber-900">
                    <ShieldAlert className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                    <span>
                      Uses LangGraph <code className="font-mono">interrupt()</code> persisted by checkpointer.
                      Resumed from Human Review Center.
                    </span>
                  </div>
                )}

                {eventsByNode.has(activeNodeObj.id) ? (
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-800">Selected Run Event</span>
                      <StatusBadge status={eventsByNode.get(activeNodeObj.id)?.status} />
                    </div>
                    <p className="text-slate-600">
                      {eventsByNode.get(activeNodeObj.id)?.summary || 'Executed'}
                    </p>
                    <p className="font-mono text-[10px] text-slate-500">
                      duration: {eventsByNode.get(activeNodeObj.id)?.duration_ms ?? 0}ms
                    </p>
                    {eventsByNode.get(activeNodeObj.id)?.route_taken && (
                      <p className="font-mono text-[10px] text-indigo-700">
                        route → {eventsByNode.get(activeNodeObj.id)?.route_taken}
                      </p>
                    )}
                    {eventsByNode.get(activeNodeObj.id)?.error && (
                      <p className="font-mono text-[10px] text-rose-700">
                        error: {eventsByNode.get(activeNodeObj.id)?.error}
                      </p>
                    )}
                  </div>
                ) : (
                  selectedSession && (
                    <p className="text-slate-500">Node was not executed in session {selectedSession.session_id}.</p>
                  )
                )}
              </>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Mermaid Definition */}
      {topology?.mermaid && (
        <Card>
          <CardHeader className="p-4 flex flex-row items-center justify-between gap-2">
            <div>
              <CardTitle>Raw Mermaid Definition</CardTitle>
              <CardDescription>Auto-generated directly from the compiled LangGraph instance</CardDescription>
            </div>
            <Button variant="outline" size="xs" onClick={handleCopyMermaid}>
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? 'Copied' : 'Copy Mermaid'}
            </Button>
          </CardHeader>
          <CardContent className="p-4 pt-2">
            <pre className={cn('overflow-x-auto rounded-lg border border-slate-200 bg-slate-950 p-4 text-xs font-mono text-slate-100 leading-relaxed max-h-72')}>
              <code>{topology.mermaid}</code>
            </pre>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
