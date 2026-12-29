import * as React from 'react';
import {
  BookOpen,
  FileText,
  IndianRupee,
  RefreshCw,
  Search,
  ShieldAlert,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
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
import type { LanguageCode, RAGDocument, RAGQueryResult } from '@/types/api';
import { formatLabel } from '@/lib/utils';

const SAMPLE_QUERIES = [
  'How much will the AC repair cost?',
  'What is the inspection fee?',
  'Is there a burning smell safety procedure?',
  'Repair ka kitna kharcha aayega?',
  'What is the warranty period on repairs?',
];

export default function KnowledgeBase() {
  const { health } = useHealth();
  const [docs, setDocs] = React.useState<RAGDocument[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [filterText, setFilterText] = React.useState('');
  const [categoryFilter, setCategoryFilter] = React.useState('all');

  // RAG tester
  const [query, setQuery] = React.useState('How much will the repair cost?');
  const [language, setLanguage] = React.useState<LanguageCode>('en');
  const [topK, setTopK] = React.useState(3);
  const [querying, setQuerying] = React.useState(false);
  const [queryError, setQueryError] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<RAGQueryResult | null>(null);

  const loadDocs = React.useCallback(async () => {
    setLoading(true);
    try {
      const list = await api.getRagDocuments();
      setDocs(list);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load indexed RAG documents');
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadDocs();
  }, [loadDocs]);

  const categories = React.useMemo(() => {
    const s = new Set<string>();
    docs.forEach((d) => {
      if (d.category) s.add(d.category);
    });
    return Array.from(s).sort();
  }, [docs]);

  const filteredDocs = React.useMemo(() => {
    const q = filterText.trim().toLowerCase();
    return docs.filter((d) => {
      if (categoryFilter !== 'all' && d.category !== categoryFilter) return false;
      if (!q) return true;
      return [d.doc_id, d.title, d.category, d.content, d.excerpt]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q));
    });
  }, [docs, filterText, categoryFilter]);

  const handleRunQuery = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!query.trim()) return;
    setQuerying(true);
    setQueryError(null);
    try {
      const res = await api.queryRag({ query: query.trim(), language, top_k: topK });
      setResult(res);
    } catch (err) {
      setQueryError(err instanceof Error ? err.message : 'RAG retrieval query failed');
    } finally {
      setQuerying(false);
    }
  };

  const chromaInfo =
    health?.chromadb && typeof health.chromadb === 'object' ? health.chromadb : null;
  const embeddingBackend = String(chromaInfo?.embedding_backend ?? 'unknown');
  const embeddingModel = String(chromaInfo?.embedding_model ?? 'unknown');
  const fallbackActive = Boolean(chromaInfo?.fallback_active);
  const collectionName = String(chromaInfo?.collection_name ?? '');

  return (
    <div className="space-y-5">
      <PageHeader
        title="Knowledge Base & RAG"
        description="Browse indexed FAQ and mock inspection price-list documents in ChromaDB, and test grounded retrieval + human escalation guardrails."
        actions={
          <Button variant="outline" onClick={() => void loadDocs()} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh Index
          </Button>
        }
      />

      {/* Active Embedding Backend Banner */}
      {chromaInfo && (
        <div
          className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-2.5 text-xs ${
            fallbackActive
              ? 'border-amber-200 bg-amber-50/80 text-amber-950'
              : 'border-emerald-200 bg-emerald-50/70 text-emerald-950'
          }`}
        >
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={fallbackActive ? 'amber' : 'emerald'}>
              {fallbackActive ? 'Fallback Embeddings' : 'Neural Multilingual Embeddings'}
            </Badge>
            <span className="font-mono text-[11px] font-medium">{embeddingModel}</span>
            <span className="text-slate-600">
              backend: <span className="font-mono">{embeddingBackend}</span>
              {collectionName && (
                <>
                  {' · '}collection: <span className="font-mono">{collectionName}</span>
                </>
              )}
            </span>
          </div>
          {fallbackActive && chromaInfo.fallback_reason ? (
            <span className="text-[11px] text-amber-800">{String(chromaInfo.fallback_reason)}</span>
          ) : (
            <span className="text-[11px] text-emerald-800">
              {String(chromaInfo.indexed_documents ?? docs.length)} documents indexed
            </span>
          )}
        </div>
      )}

      {/* Policy Highlight Callout */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="flex items-start gap-3 rounded-xl border border-indigo-200 bg-indigo-50/70 p-4 text-xs text-indigo-950">
          <IndianRupee className="h-5 w-5 text-indigo-600 shrink-0 mt-0.5" />
          <div>
            <p className="font-semibold">Mock Inspection Fee Policy — ₹249</p>
            <p className="mt-1 text-indigo-900 leading-relaxed">
              The knowledge base contains only a mock visiting/inspection fee policy (₹249). It intentionally
              excludes fixed repair estimates to prevent hallucinated quotes.
            </p>
          </div>
        </div>
        <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs text-amber-950">
          <ShieldAlert className="h-5 w-5 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <p className="font-semibold">Unknown Repair Cost Policy — Always Escalate</p>
            <p className="mt-1 text-amber-900 leading-relaxed">
              Final repair costs cannot be determined before on-site diagnosis. Queries asking for repair
              quotes or unsupported topics must flag <code className="font-mono font-semibold">escalate_to_human = true</code>.
            </p>
          </div>
        </div>
      </div>

      {error && <ErrorBanner message={error} onRetry={() => void loadDocs()} />}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* Interactive RAG Retrieval Tester */}
        <Card className="lg:col-span-5">
          <CardHeader className="p-5">
            <CardTitle>RAG Retrieval Tester</CardTitle>
            <CardDescription>Executes live POST /api/v1/rag/query against ChromaDB</CardDescription>
          </CardHeader>
          <CardContent className="p-5 space-y-4">
            <form onSubmit={handleRunQuery} className="space-y-3">
              <div>
                <label htmlFor="rag-query" className="block text-xs font-medium text-slate-700 mb-1">
                  Customer Question
                </label>
                <Input
                  id="rag-query"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Ask an FAQ or pricing question…"
                />
              </div>

              <div className="flex flex-wrap gap-1.5">
                {SAMPLE_QUERIES.map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    onClick={() => setQuery(sample)}
                    className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] text-slate-700 hover:bg-indigo-50 hover:border-indigo-300 hover:text-indigo-700 transition-colors"
                  >
                    {sample}
                  </button>
                ))}
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="rag-lang" className="block text-xs font-medium text-slate-700 mb-1">
                    Language
                  </label>
                  <Select
                    id="rag-lang"
                    className="w-full"
                    value={language}
                    onChange={(e) => setLanguage(e.target.value as LanguageCode)}
                  >
                    <option value="en">English (en)</option>
                    <option value="hi">Hindi (hi)</option>
                    <option value="hinglish">Hinglish</option>
                  </Select>
                </div>
                <div>
                  <label htmlFor="rag-topk" className="block text-xs font-medium text-slate-700 mb-1">
                    Top-K Results
                  </label>
                  <Select
                    id="rag-topk"
                    className="w-full"
                    value={String(topK)}
                    onChange={(e) => setTopK(Number(e.target.value))}
                  >
                    {[1, 2, 3, 4, 5, 6].map((k) => (
                      <option key={k} value={k}>
                        {k}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>

              <Button type="submit" variant="primary" className="w-full" disabled={querying || !query.trim()}>
                <Search className="h-3.5 w-3.5" />
                {querying ? 'Retrieving…' : 'Run Retrieval Query'}
              </Button>
            </form>

            {queryError && <ErrorBanner title="Query failed" message={queryError} />}

            {result && (
              <div className="space-y-3 pt-2 border-t border-slate-100 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={result.grounding_status} />
                  <Badge tone={result.escalate_to_human ? 'amber' : 'emerald'}>
                    {result.escalate_to_human ? 'Escalates to Human' : 'No Escalation'}
                  </Badge>
                  <span className="font-mono text-[11px] text-slate-500">
                    top_score: {result.top_score.toFixed(3)}
                  </span>
                  {result.model_used && (
                    <Badge tone="slate" className="font-mono">
                      model: {result.model_used}
                    </Badge>
                  )}
                </div>

                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-1">
                  <p className="text-[10px] font-semibold uppercase text-slate-400">Grounded Answer</p>
                  <p className="text-slate-800 leading-relaxed whitespace-pre-wrap">{result.answer}</p>
                </div>

                {result.escalate_to_human && result.escalation_reason && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-900">
                    <strong>Escalation Reason:</strong> {result.escalation_reason}
                  </div>
                )}

                <div className="space-y-2">
                  <p className="font-semibold text-slate-900">
                    Retrieved Sources ({result.sources.length})
                  </p>
                  {result.sources.map((src) => {
                    const pct = Math.max(0, Math.min(100, Math.round(src.score * 100)));
                    return (
                      <div key={src.doc_id} className="rounded-lg border border-slate-200 bg-white p-3 space-y-1.5">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <p className="font-medium text-slate-900 truncate">{src.title}</p>
                            <p className="font-mono text-[10px] text-slate-400">
                              {src.doc_id} · {src.category}
                            </p>
                          </div>
                          <span className="font-mono text-[11px] font-semibold text-indigo-700 shrink-0 tabular-nums">
                            {src.score.toFixed(3)}
                          </span>
                        </div>
                        <div className="h-1.5 w-full rounded-full bg-slate-100 overflow-hidden">
                          <div
                            className="h-full rounded-full bg-indigo-600 transition-all"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <p className="text-[11px] text-slate-600 leading-relaxed">{src.excerpt}</p>
                        {src.score_interpretation && (
                          <p className="text-[10px] text-slate-400 italic">{src.score_interpretation}</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Indexed Documents */}
        <Card className="lg:col-span-7">
          <CardHeader className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <CardTitle>Indexed FAQ & Price List Documents ({filteredDocs.length})</CardTitle>
              <CardDescription>Source records served from GET /api/v1/rag/documents</CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Input
                value={filterText}
                onChange={(e) => setFilterText(e.target.value)}
                placeholder="Filter docs…"
                className="w-44"
                aria-label="Filter knowledge base documents"
              />
              <Select
                aria-label="Filter by category"
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
              >
                <option value="all">All Categories</option>
                {categories.map((c) => (
                  <option key={c} value={c}>
                    {formatLabel(c)}
                  </option>
                ))}
              </Select>
            </div>
          </CardHeader>
          <CardContent className="p-5 space-y-3">
            {loading && docs.length === 0 ? (
              Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-24 w-full" />)
            ) : filteredDocs.length === 0 ? (
              <EmptyState
                icon={BookOpen}
                title="No indexed documents found"
                description="Verify that data/faq files are ingested into ChromaDB and exposed via /api/v1/rag/documents."
              />
            ) : (
              filteredDocs.map((doc) => {
                const body = doc.content || doc.excerpt || '';
                const highlightsFee = body.includes('249') || doc.title.toLowerCase().includes('fee') || doc.category.toLowerCase().includes('pric');
                return (
                  <div
                    key={doc.doc_id}
                    className={`rounded-xl border p-4 space-y-2 ${
                      highlightsFee ? 'border-indigo-200 bg-indigo-50/30' : 'border-slate-200 bg-white'
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <FileText className="h-4 w-4 text-indigo-600 shrink-0" />
                        <h4 className="text-sm font-semibold text-slate-900 truncate">{doc.title}</h4>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                        <Badge tone={highlightsFee ? 'indigo' : 'slate'}>
                          {formatLabel(doc.category)}
                        </Badge>
                        {doc.language && (
                          <Badge tone="sky" className="uppercase font-mono">
                            {doc.language}
                          </Badge>
                        )}
                      </div>
                    </div>
                    <p className="text-xs text-slate-700 leading-relaxed whitespace-pre-wrap">{body}</p>
                    <div className="flex flex-wrap items-center gap-2 text-[10px] font-mono text-slate-400">
                      <span>{doc.doc_id}</span>
                      {doc.source_file && <span>· {doc.source_file}</span>}
                    </div>
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
