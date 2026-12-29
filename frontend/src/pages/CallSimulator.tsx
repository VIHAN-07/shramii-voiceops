import * as React from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ExternalLink,
  Mic,
  MicOff,
  PhoneCall,
  PhoneOff,
  Radio,
  Send,
  ShieldAlert,
  User,
  Volume2,
  VolumeX,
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
} from '@/components/ui';
import { EmptyState } from '@/components/shared/EmptyState';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { JsonViewer } from '@/components/shared/JsonViewer';
import { PageHeader } from '@/components/shared/PageHeader';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { useSpeech } from '@/hooks/useSpeech';
import { api } from '@/services/api';
import type {
  CallSessionResponse,
  LanguageCode,
  NodeExecutionEvent,
  RAGQueryResult,
  VisitRecord,
} from '@/types/api';
import { cn, formatAppliance, formatShortTime, safeExternalUrl } from '@/lib/utils';

const DTMF_KEYS: Array<{ key: string; hint?: string }> = [
  { key: '1', hint: 'Confirm' },
  { key: '2', hint: 'Cancel' },
  { key: '3', hint: 'Resched.' },
  { key: '4' },
  { key: '5' },
  { key: '6' },
  { key: '7', hint: 'Invalid' },
  { key: '8' },
  { key: '9' },
  { key: '*' },
  { key: '0' },
  { key: '#' },
];

const QUICK_CHIPS: Array<{ label: string; value: string; lang?: LanguageCode }> = [
  { label: 'Hinglish confirm', value: 'Haan ji, kal subah confirm kar do please', lang: 'hinglish' },
  { label: 'Hindi reschedule', value: 'Kal 4 se 6 baje aa sakte ho kya?', lang: 'hinglish' },
  { label: 'Not home', value: 'Actually, I will not be home tomorrow', lang: 'en' },
  { label: 'Ambiguous reply', value: 'Come sometime after lunch, maybe', lang: 'en' },
  { label: 'Burning smell', value: 'There is a burning smell coming from the appliance', lang: 'en' },
  { label: 'Repair cost?', value: 'How much will the repair cost?', lang: 'en' },
  { label: 'Do not call', value: 'Do not call me again', lang: 'en' },
];

export default function CallSimulator() {
  const [searchParams] = useSearchParams();
  const initialVisitId = searchParams.get('visitId') || '';

  const [visits, setVisits] = React.useState<VisitRecord[]>([]);
  const [visitsLoading, setVisitsLoading] = React.useState(true);
  const [selectedVisitId, setSelectedVisitId] = React.useState(initialVisitId);
  const [language, setLanguage] = React.useState<LanguageCode>('en');

  const [session, setSession] = React.useState<CallSessionResponse | null>(null);
  const [nodeEvents, setNodeEvents] = React.useState<NodeExecutionEvent[]>([]);
  const [streamMode, setStreamMode] = React.useState<'idle' | 'sse' | 'polling'>('idle');
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [textInput, setTextInput] = React.useState('');

  const speech = useSpeech(language);
  const lastSpokenRef = React.useRef<string>('');
  const transcriptEndRef = React.useRef<HTMLDivElement | null>(null);

  React.useEffect(() => {
    let active = true;
    (async () => {
      setVisitsLoading(true);
      try {
        const list = await api.getVisits();
        if (!active) return;
        setVisits(list);
        if (!selectedVisitId && list.length > 0) {
          const fallbackId = initialVisitId && list.some((v) => v.visit_id === initialVisitId)
            ? initialVisitId
            : list[0].visit_id;
          setSelectedVisitId(fallbackId);
        }
      } catch (err) {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Failed to load visits');
      } finally {
        if (active) setVisitsLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [initialVisitId, selectedVisitId]);

  const selectedVisit = React.useMemo(
    () => visits.find((v) => v.visit_id === selectedVisitId) ?? null,
    [visits, selectedVisitId]
  );

  // Sync latest node events and optional TTS auto-playback
  React.useEffect(() => {
    if (!session) return;
    if (Array.isArray(session.node_events) && session.node_events.length > 0) {
      setNodeEvents(session.node_events);
    }
    if (
      speech.ttsEnabled &&
      session.latest_agent_message &&
      session.latest_agent_message !== lastSpokenRef.current
    ) {
      lastSpokenRef.current = session.latest_agent_message;
      speech.speak(session.latest_agent_message, session.language || language);
    }
  }, [session, speech.ttsEnabled, speech.speak, language]);

  React.useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [session?.turns?.length]);

  // Wire SSE /calls/sessions/{id}/stream with graceful polling fallback
  React.useEffect(() => {
    if (!session?.session_id) {
      setStreamMode('idle');
      return;
    }
    if (session.status === 'ended' || session.status === 'completed') {
      setStreamMode('idle');
      return;
    }

    let closed = false;
    let pollTimer: number | null = null;
    let es: EventSource | null = null;

    const startPolling = () => {
      if (closed || pollTimer !== null) return;
      setStreamMode('polling');
      pollTimer = window.setInterval(async () => {
        if (closed) return;
        try {
          const latest = await api.getCallSession(session.session_id);
          if (!closed) {
            setSession(latest);
            if (Array.isArray(latest.node_events)) {
              setNodeEvents(latest.node_events);
            }
            if (latest.status === 'ended' || latest.status === 'completed') {
              if (pollTimer !== null) {
                window.clearInterval(pollTimer);
                pollTimer = null;
              }
            }
          }
        } catch {
          // Keep UI resilient; user actions surface explicit errors
        }
      }, 3000);
    };

    if (typeof EventSource !== 'undefined') {
      try {
        es = new EventSource(api.getCallStreamUrl(session.session_id));
        setStreamMode('sse');

        const handleEvent = (ev: MessageEvent) => {
          try {
            const payload = JSON.parse(ev.data) as NodeExecutionEvent & { type?: string; node_events?: NodeExecutionEvent[] };
            if (Array.isArray(payload.node_events)) {
              setNodeEvents(payload.node_events);
            } else if (payload.node_name) {
              setNodeEvents((prev) => {
                const key = `${payload.node_name}-${payload.timestamp || ''}-${payload.status}`;
                if (prev.some((p) => `${p.node_name}-${p.timestamp || ''}-${p.status}` === key)) {
                  return prev;
                }
                return [...prev, payload];
              });
            }
          } catch {
            // ignore malformed heartbeat messages
          }
        };

        es.onmessage = handleEvent;
        es.addEventListener('node_event', handleEvent as EventListener);
        es.onerror = () => {
          es?.close();
          es = null;
          startPolling();
        };
      } catch {
        startPolling();
      }
    } else {
      startPolling();
    }

    return () => {
      closed = true;
      es?.close();
      if (pollTimer !== null) window.clearInterval(pollTimer);
    };
  }, [session?.session_id, session?.status]);

  const handleStartCall = async () => {
    if (!selectedVisitId) return;
    setBusy(true);
    setError(null);
    lastSpokenRef.current = '';
    setNodeEvents([]);
    try {
      const started = await api.startCallSession({ visit_id: selectedVisitId, language });
      setSession(started);
      setNodeEvents(started.node_events || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to start simulated call');
    } finally {
      setBusy(false);
    }
  };

  const handleSendInput = async (
    channel: 'dtmf' | 'text' | 'speech',
    value: string,
    overrideLang?: LanguageCode
  ) => {
    if (!session || !value.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.sendCallInput(session.session_id, {
        channel,
        value: value.trim(),
        language: overrideLang ?? language,
      });
      setSession(updated);
      setNodeEvents(updated.node_events || []);
      if (channel === 'text' || channel === 'speech') setTextInput('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send input to agent');
    } finally {
      setBusy(false);
    }
  };

  const handleNoAnswer = async () => {
    if (!session) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.simulateNoAnswer(session.session_id);
      setSession(updated);
      setNodeEvents(updated.node_events || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to simulate no answer');
    } finally {
      setBusy(false);
    }
  };

  const handleEndCall = async () => {
    if (!session) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.endCallSession(session.session_id);
      setSession(updated);
      setNodeEvents(updated.node_events || []);
      speech.stopSpeaking();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to end simulated call');
    } finally {
      setBusy(false);
    }
  };

  const canSendInput =
    !!session &&
    session.status !== 'ended' &&
    session.status !== 'completed' &&
    session.status !== 'interrupted_human_review' &&
    !busy;

  const ragResult = session?.rag_result as RAGQueryResult | null | undefined;
  const traceHref = safeExternalUrl(session?.trace_url);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Call Simulator"
        description="Interactive simulated outbound confirmation call wired to the live LangGraph workflow, DTMF handler, Detail Agent, RAG, and PostgreSQL."
      />

      {/* Simulation disclosure banner */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
        <div className="flex items-center gap-2">
          <Radio className="h-4 w-4 text-amber-600 shrink-0" />
          <span>
            <strong>Simulated Call Environment:</strong> No PSTN or real phone call is ever placed. All
            DTMF, text, and browser speech inputs execute locally against Shramii VoiceOps APIs.
          </span>
        </div>
        {streamMode !== 'idle' && (
          <Badge tone={streamMode === 'sse' ? 'emerald' : 'sky'} className="shrink-0 font-mono">
            Trace Stream: {streamMode.toUpperCase()}
          </Badge>
        )}
      </div>

      {error && <ErrorBanner message={error} />}

      {/* Controls Bar */}
      <Card>
        <CardContent className="p-4 flex flex-col lg:flex-row lg:items-end justify-between gap-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:flex lg:items-end gap-3 flex-1">
            <div className="min-w-[260px] flex-1">
              <label htmlFor="visit-select" className="block text-xs font-medium text-slate-700 mb-1">
                Customer / Visit
              </label>
              <Select
                id="visit-select"
                className="w-full"
                value={selectedVisitId}
                onChange={(e) => setSelectedVisitId(e.target.value)}
                disabled={visitsLoading || busy}
              >
                {visits.length === 0 ? (
                  <option value="">No visits available</option>
                ) : (
                  visits.map((v) => (
                    <option key={v.visit_id} value={v.visit_id}>
                      {v.visit_id} · {v.customer_name || v.customer_id} ({formatAppliance(v.appliance_type)} ·{' '}
                      {v.scheduled_slot || v.time_slot || 'unassigned'})
                      {v.do_not_call ? ' [DNC]' : ''}
                    </option>
                  ))
                )}
              </Select>
            </div>

            <div className="w-full sm:w-40">
              <label htmlFor="lang-select" className="block text-xs font-medium text-slate-700 mb-1">
                Language
              </label>
              <Select
                id="lang-select"
                className="w-full"
                value={language}
                onChange={(e) => setLanguage(e.target.value as LanguageCode)}
                disabled={busy}
              >
                <option value="en">English (en)</option>
                <option value="hi">Hindi (hi)</option>
                <option value="hinglish">Hinglish</option>
              </Select>
            </div>

            <Button
              variant="primary"
              onClick={handleStartCall}
              disabled={!selectedVisitId || busy}
              className="w-full sm:w-auto"
            >
              <PhoneCall className="h-4 w-4" />
              Start Simulated Call
            </Button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {session && <StatusBadge status={session.status} />}
            <Button
              variant="outline"
              size="sm"
              onClick={handleNoAnswer}
              disabled={!session || busy || session.status === 'ended'}
            >
              Simulate No Answer
            </Button>
            <Button
              variant="danger"
              size="sm"
              onClick={handleEndCall}
              disabled={!session || busy || session.status === 'ended'}
            >
              <PhoneOff className="h-3.5 w-3.5" />
              End Call
            </Button>
          </div>
        </CardContent>

        {selectedVisit?.do_not_call && (
          <div className="border-t border-violet-200 bg-violet-50 px-4 py-2.5 flex items-center gap-2 text-xs text-violet-800">
            <AlertTriangle className="h-4 w-4 text-violet-600 shrink-0" />
            <span>
              <strong>Do Not Call (DNC) Active:</strong> {selectedVisit.customer_name || selectedVisit.customer_id}{' '}
              opted out of automated calls. Starting a call lets you verify DNC guardrails preserve the
              visit record without sending automated follow-ups.
            </span>
          </div>
        )}
      </Card>

      {/* Main 3-Column Operations Grid */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        {/* Left: DTMF + Speech Controls */}
        <Card className="xl:col-span-3">
          <CardHeader className="p-4">
            <CardTitle>DTMF Keypad & Voice</CardTitle>
            <CardDescription>Simulate keypad press or browser Web Speech API</CardDescription>
          </CardHeader>
          <CardContent className="p-4 space-y-4">
            <div className="grid grid-cols-3 gap-2">
              {DTMF_KEYS.map(({ key, hint }) => (
                <button
                  key={key}
                  type="button"
                  disabled={!canSendInput}
                  onClick={() => void handleSendInput('dtmf', key)}
                  className={cn(
                    'flex flex-col items-center justify-center h-14 rounded-lg border transition-colors',
                    key === '1' && 'border-emerald-200 bg-emerald-50/40 hover:bg-emerald-50 text-emerald-900',
                    key === '2' && 'border-rose-200 bg-rose-50/40 hover:bg-rose-50 text-rose-900',
                    key === '3' && 'border-sky-200 bg-sky-50/40 hover:bg-sky-50 text-sky-900',
                    key === '7' && 'border-amber-200 bg-amber-50/40 hover:bg-amber-50 text-amber-900',
                    !['1', '2', '3', '7'].includes(key) &&
                      'border-slate-200 bg-white hover:bg-slate-50 text-slate-900',
                    'disabled:opacity-45 disabled:cursor-not-allowed'
                  )}
                >
                  <span className="text-base font-semibold font-mono leading-none">{key}</span>
                  {hint && <span className="mt-1 text-[10px] font-medium text-slate-500">{hint}</span>}
                </button>
              ))}
            </div>

            {/* Browser Speech Controls */}
            <div className="pt-3 border-t border-slate-100 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-slate-700">Agent Audio (TTS)</span>
                <Button
                  variant={speech.ttsEnabled ? 'primary' : 'outline'}
                  size="xs"
                  disabled={!speech.ttsSupported}
                  onClick={() => {
                    const next = !speech.ttsEnabled;
                    speech.setTtsEnabled(next);
                    if (!next) {
                      speech.stopSpeaking();
                    } else if (session?.latest_agent_message) {
                      speech.speak(session.latest_agent_message, session.language || language);
                    }
                  }}
                >
                  {speech.ttsEnabled ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
                  {speech.ttsEnabled ? 'TTS On' : 'TTS Off'}
                </Button>
              </div>
              {session?.latest_agent_message && speech.ttsSupported && (
                <Button
                  variant="ghost"
                  size="xs"
                  className="w-full justify-center border border-slate-200"
                  onClick={() =>
                    speech.speaking
                      ? speech.stopSpeaking()
                      : speech.speak(session.latest_agent_message, session.language || language)
                  }
                >
                  {speech.speaking ? 'Stop Playback' : 'Play Latest Agent Prompt'}
                </Button>
              )}
              {!speech.ttsSupported && (
                <p className="text-[11px] text-slate-500">
                  Browser Text-to-Speech unavailable — full text transcript is displayed.
                </p>
              )}

              <div className="pt-2">
                <Button
                  variant={speech.listening ? 'danger' : 'outline'}
                  size="sm"
                  className="w-full"
                  disabled={!canSendInput || !speech.sttSupported}
                  onClick={() => {
                    if (speech.listening) {
                      speech.stopListening();
                    } else {
                      speech.startListening((transcript) => {
                        void handleSendInput('speech', transcript);
                      });
                    }
                  }}
                >
                  {speech.listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
                  {speech.listening ? 'Listening… Click to Stop' : 'Speak via Microphone'}
                </Button>
                {!speech.sttSupported && (
                  <p className="mt-1.5 text-[11px] text-slate-500">
                    Speech-to-Text not supported in this browser; use text input or DTMF keys above.
                  </p>
                )}
              </div>

              {speech.speechError && (
                <p className="rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800">
                  {speech.speechError}
                </p>
              )}
            </div>
          </CardContent>
        </Card>

        {/* Center: Conversation Timeline + Free-Text */}
        <Card className="xl:col-span-5 flex flex-col">
          <CardHeader className="p-4 flex flex-row items-center justify-between gap-2">
            <div>
              <CardTitle>Live Conversation Timeline</CardTitle>
              <CardDescription>
                {session
                  ? `Session ${session.session_id} · Thread ${session.thread_id}`
                  : 'Select a visit and click Start Simulated Call'}
              </CardDescription>
            </div>
            {session && <StatusBadge status={session.confirmation_status} />}
          </CardHeader>
          <CardContent className="p-4 flex-1 flex flex-col gap-3">
            <div className="h-80 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50/70 p-3 space-y-3">
              {!session ? (
                <EmptyState
                  icon={PhoneCall}
                  title="No active simulated call"
                  description="Pick a customer visit above and start a simulated call to receive the Calling Agent prompt."
                  className="h-full border-0 bg-transparent py-8"
                />
              ) : (session.turns || []).length === 0 ? (
                <div className="flex items-start gap-2.5">
                  <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-white">
                    <Bot className="h-4 w-4" />
                  </div>
                  <div className="rounded-xl rounded-tl-sm border border-indigo-100 bg-white px-3.5 py-2.5 text-xs text-slate-800 shadow-xs max-w-[85%]">
                    <p>{session.latest_agent_message}</p>
                  </div>
                </div>
              ) : (
                session.turns.map((turn, idx) => {
                  const role = (turn.role || turn.speaker || 'system').toLowerCase();
                  const isAgent = role === 'agent' || role === 'assistant';
                  const isSystem = role === 'system';
                  const content = turn.text || turn.message || turn.value || '';

                  if (isSystem) {
                    return (
                      <div key={idx} className="text-center">
                        <span className="inline-flex items-center gap-1 rounded-full bg-slate-200/80 px-2.5 py-0.5 text-[10px] font-medium text-slate-600">
                          {content}
                        </span>
                      </div>
                    );
                  }

                  return (
                    <div
                      key={idx}
                      className={cn('flex items-start gap-2', isAgent ? 'justify-start' : 'justify-end')}
                    >
                      {isAgent && (
                        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-white">
                          <Bot className="h-3.5 w-3.5" />
                        </div>
                      )}
                      <div
                        className={cn(
                          'rounded-xl px-3.5 py-2 text-xs max-w-[82%] shadow-xs border',
                          isAgent
                            ? 'rounded-tl-sm bg-white border-slate-200 text-slate-800'
                            : 'rounded-tr-sm bg-indigo-600 border-indigo-600 text-white'
                        )}
                      >
                        <p className="whitespace-pre-wrap break-words leading-relaxed">{content}</p>
                        <div
                          className={cn(
                            'mt-1 flex items-center gap-2 text-[10px]',
                            isAgent ? 'text-slate-400' : 'text-indigo-200'
                          )}
                        >
                          {turn.channel && <span className="uppercase font-mono">{turn.channel}</span>}
                          {(turn.timestamp || turn.created_at) && (
                            <span className="font-mono">{formatShortTime(turn.timestamp || turn.created_at)}</span>
                          )}
                        </div>
                      </div>
                      {!isAgent && (
                        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-200 text-slate-700">
                          <User className="h-3.5 w-3.5" />
                        </div>
                      )}
                    </div>
                  );
                })
              )}
              <div ref={transcriptEndRef} />
            </div>

            {session?.status === 'interrupted_human_review' && (
              <div className="flex items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-900">
                <div className="flex items-center gap-2">
                  <ShieldAlert className="h-4 w-4 text-amber-600 shrink-0" />
                  <span>
                    LangGraph paused at <code className="font-mono font-semibold">human_review_interrupt</code>.
                    Resolve the escalated case to resume execution.
                  </span>
                </div>
                {session.human_review_case_id && (
                  <Link to={`/human-review?caseId=${encodeURIComponent(session.human_review_case_id)}`}>
                    <Button variant="outline" size="xs" className="bg-white shrink-0">
                      Open Review
                    </Button>
                  </Link>
                )}
              </div>
            )}

            {/* Quick demo chips */}
            <div className="space-y-1.5">
              <p className="text-[11px] font-medium text-slate-500">Quick demo utterances</p>
              <div className="flex flex-wrap gap-1.5">
                {QUICK_CHIPS.map((chip) => (
                  <button
                    key={chip.label}
                    type="button"
                    disabled={!canSendInput}
                    onClick={() => void handleSendInput('text', chip.value, chip.lang)}
                    className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 transition-colors disabled:opacity-45 disabled:cursor-not-allowed"
                    title={chip.value}
                  >
                    {chip.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Free-text composer */}
            <form
              className="flex items-center gap-2 pt-1"
              onSubmit={(e) => {
                e.preventDefault();
                void handleSendInput('text', textInput);
              }}
            >
              <Input
                value={textInput}
                onChange={(e) => setTextInput(e.target.value)}
                placeholder={
                  session
                    ? 'Type customer reply (English, Hindi, or Hinglish)…'
                    : 'Start a simulated call first'
                }
                disabled={!canSendInput}
                aria-label="Simulated customer message"
              />
              <Button type="submit" variant="primary" disabled={!canSendInput || !textInput.trim()}>
                <Send className="h-3.5 w-3.5" />
                Send
              </Button>
            </form>
          </CardContent>
        </Card>

        {/* Right: LangGraph Node Execution + Decision + Extracted JSON + RAG */}
        <div className="xl:col-span-4 space-y-4">
          {/* Decision Explanation */}
          <Card>
            <CardHeader className="p-4 flex flex-row items-center justify-between gap-2">
              <CardTitle>Decision Explanation</CardTitle>
              {traceHref && (
                <a
                  href={traceHref}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-600 hover:underline"
                >
                  LangSmith Trace
                  <ExternalLink className="h-3 w-3" />
                </a>
              )}
            </CardHeader>
            <CardContent className="p-4 space-y-2.5 text-xs">
              {session?.decision_reason ? (
                <div className="flex items-start gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-slate-800">
                  <CheckCircle2 className="h-4 w-4 text-indigo-600 shrink-0 mt-0.5" />
                  <p className="leading-relaxed">{session.decision_reason}</p>
                </div>
              ) : (
                <p className="text-slate-500">Decision rationale appears once the Decision Agent evaluates a turn.</p>
              )}

              {session && (
                <div className="flex flex-wrap gap-2 text-[11px] text-slate-600 font-mono">
                  <span className="rounded bg-slate-100 px-2 py-0.5">retries: {session.retry_count}</span>
                  <span className="rounded bg-slate-100 px-2 py-0.5">
                    clarifications: {session.clarification_count}
                  </span>
                  {session.call_outcome && (
                    <span className="rounded bg-slate-100 px-2 py-0.5">outcome: {session.call_outcome}</span>
                  )}
                </div>
              )}

              {session?.available_alternatives && session.available_alternatives.length > 0 && (
                <div className="pt-1 space-y-1">
                  <p className="text-[11px] font-semibold text-slate-700">Suggested alternative slots:</p>
                  <div className="flex flex-wrap gap-1.5">
                    {session.available_alternatives.map((alt) => (
                      <Badge key={alt.technician_slot_id} tone="sky" className="font-mono">
                        {alt.technician_id} · {alt.slot_label || alt.time_slot}
                      </Badge>
                    ))}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          {/* LangGraph Node Execution */}
          <Card>
            <CardHeader className="p-4">
              <CardTitle>LangGraph Node Execution</CardTitle>
              <CardDescription>Live events from /calls/sessions/{'{id}'}/stream</CardDescription>
            </CardHeader>
            <CardContent className="p-4 max-h-56 overflow-y-auto space-y-2">
              {nodeEvents.length === 0 ? (
                <p className="text-xs text-slate-500">No graph node events yet.</p>
              ) : (
                nodeEvents.map((ev, idx) => (
                  <div
                    key={`${ev.node_name}-${idx}`}
                    className="rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2 space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-semibold text-slate-900 truncate">
                        {ev.node_name}
                      </span>
                      <div className="flex items-center gap-1.5 shrink-0">
                        {typeof ev.duration_ms === 'number' && (
                          <span className="font-mono text-[10px] text-slate-500 tabular-nums">
                            {ev.duration_ms}ms
                          </span>
                        )}
                        <StatusBadge status={ev.status} />
                      </div>
                    </div>
                    {ev.summary && <p className="text-[11px] text-slate-600">{ev.summary}</p>}
                    {ev.route_taken && (
                      <p className="text-[10px] font-mono text-indigo-700">route → {ev.route_taken}</p>
                    )}
                    {ev.error && <p className="text-[10px] font-mono text-rose-700">error: {ev.error}</p>}
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          {/* Structured JSON Preview */}
          <Card>
            <CardHeader className="p-4">
              <CardTitle>Structured JSON (DetailExtraction)</CardTitle>
              <CardDescription>Strict Pydantic-validated extraction output</CardDescription>
            </CardHeader>
            <CardContent className="p-4 pt-3">
              <JsonViewer
                title="DetailExtraction"
                data={session?.extracted_details ?? null}
                emptyText="No structured extraction recorded for this call yet."
                maxHeightClass="max-h-60"
              />
            </CardContent>
          </Card>

          {/* RAG Sources */}
          {ragResult && (
            <Card>
              <CardHeader className="p-4 flex flex-row items-center justify-between gap-2">
                <div>
                  <CardTitle>RAG Knowledge Sources</CardTitle>
                  <CardDescription>Grounding & escalation decision for customer question</CardDescription>
                </div>
                <StatusBadge status={ragResult.grounding_status} />
              </CardHeader>
              <CardContent className="p-4 space-y-2.5 text-xs">
                {ragResult.answer && <p className="text-slate-700">{ragResult.answer}</p>}
                {ragResult.escalate_to_human && (
                  <div className="rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-900">
                    <strong>Escalated to Human:</strong> {ragResult.escalation_reason || 'Policy requires human quote/confirmation.'}
                  </div>
                )}
                {(ragResult.sources || []).map((src) => (
                  <div key={src.doc_id} className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-slate-900 truncate">{src.title}</span>
                      <span className="font-mono text-[10px] text-indigo-700 shrink-0">
                        score: {src.score.toFixed(2)}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-600 line-clamp-3">{src.excerpt}</p>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
