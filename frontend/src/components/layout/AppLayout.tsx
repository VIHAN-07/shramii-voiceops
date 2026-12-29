import * as React from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  Activity,
  BookOpen,
  CalendarDays,
  Cpu,
  FlaskConical,
  LayoutDashboard,
  ListChecks,
  Menu,
  PhoneCall,
  Radio,
  ShieldAlert,
  Users,
  Workflow,
  X,
} from 'lucide-react';
import { isServiceUp, useHealth } from '@/hooks/useHealth';
import { cn } from '@/lib/utils';

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  group: 'Operations' | 'Intelligence' | 'Governance';
}

const NAV_ITEMS: NavItem[] = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, group: 'Operations' },
  { to: '/simulator', label: 'Call Simulator', icon: PhoneCall, group: 'Operations' },
  { to: '/schedule', label: 'Technician Schedule', icon: CalendarDays, group: 'Operations' },
  { to: '/visits', label: 'Customers & Visits', icon: Users, group: 'Operations' },
  { to: '/waiting-list', label: 'Waiting List', icon: ListChecks, group: 'Operations' },
  { to: '/human-review', label: 'Human Review', icon: ShieldAlert, group: 'Operations' },
  { to: '/workflow', label: 'Agent Workflow', icon: Workflow, group: 'Intelligence' },
  { to: '/knowledge-base', label: 'Knowledge Base', icon: BookOpen, group: 'Intelligence' },
  { to: '/logs', label: 'Logs & Observability', icon: Activity, group: 'Governance' },
  { to: '/test-lab', label: 'Test Lab', icon: FlaskConical, group: 'Governance' },
];

const NAV_GROUPS: Array<NavItem['group']> = ['Operations', 'Intelligence', 'Governance'];

function HealthDot({ label, up }: { label: string; up: boolean | null }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] text-slate-600" title={`${label}: ${up === null ? 'unknown' : up ? 'online' : 'offline'}`}>
      <span
        className={cn(
          'h-1.5 w-1.5 rounded-full',
          up === true && 'bg-emerald-500',
          up === false && 'bg-rose-500',
          up === null && 'bg-slate-300'
        )}
      />
      {label}
    </span>
  );
}

function SidebarContent({ onNavigate }: { onNavigate?: () => void }) {
  const { health, error } = useHealth();

  const pgUp = isServiceUp(health?.postgres ?? health?.services?.postgres);
  const mongoUp = isServiceUp(health?.mongodb ?? health?.services?.mongodb);
  const chromaUp = isServiceUp(health?.chromadb ?? health?.services?.chromadb);
  const lsUp =
    typeof health?.langsmith_enabled === 'boolean'
      ? health.langsmith_enabled
      : health?.langsmith && typeof health.langsmith === 'object' && 'enabled' in health.langsmith
        ? Boolean((health.langsmith as Record<string, unknown>).enabled)
        : isServiceUp(health?.langsmith ?? health?.services?.langsmith);

  return (
    <div className="flex h-full flex-col bg-white border-r border-slate-200">
      {/* Brand */}
      <div className="flex h-14 items-center gap-2.5 px-4 border-b border-slate-100 shrink-0">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white shrink-0">
          <svg viewBox="0 0 24 24" fill="none" className="h-4 w-4" aria-hidden="true">
            <path
              d="M4 12h3l2-5 4 10 2-5h5"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </div>
        <div className="min-w-0">
          <p className="text-sm font-semibold tracking-tight text-slate-900 leading-tight truncate">
            Shramii VoiceOps
          </p>
          <p className="text-[10px] font-medium uppercase tracking-wider text-slate-400">
            Operations Console
          </p>
        </div>
      </div>

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-5" aria-label="Main navigation">
        {NAV_GROUPS.map((group) => (
          <div key={group}>
            <p className="px-2.5 mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              {group}
            </p>
            <div className="space-y-0.5">
              {NAV_ITEMS.filter((item) => item.group === group).map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.to === '/'}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      cn(
                        'flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium transition-colors duration-150',
                        isActive
                          ? 'bg-indigo-50 text-indigo-700'
                          : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                      )
                    }
                  >
                    {({ isActive }) => (
                      <>
                        <Icon
                          className={cn(
                            'h-4 w-4 shrink-0',
                            isActive ? 'text-indigo-600' : 'text-slate-400'
                          )}
                        />
                        <span className="truncate">{item.label}</span>
                      </>
                    )}
                  </NavLink>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {/* Footer status */}
      <div className="border-t border-slate-100 bg-slate-50/70 px-4 py-3 shrink-0 space-y-2">
        <div className="grid grid-cols-2 gap-x-2 gap-y-1">
          <HealthDot label="Postgres" up={error ? false : pgUp} />
          <HealthDot label="MongoDB" up={error ? false : mongoUp} />
          <HealthDot label="Chroma" up={error ? false : chromaUp} />
          <HealthDot label="LangSmith" up={error ? false : lsUp} />
        </div>
        {health?.chromadb && typeof health.chromadb === 'object' && health.chromadb.embedding_model && (
          <p
            className="truncate font-mono text-[9.5px] text-slate-500"
            title={`ChromaDB embeddings: ${String(health.chromadb.embedding_backend || '')} (${String(health.chromadb.embedding_model)})`}
          >
            EMB: {String(health.chromadb.embedding_model)}
          </p>
        )}
        <p className="text-[10px] text-slate-400 leading-snug">
          Fictional demo data · Timezone Asia/Kolkata (IST)
        </p>
      </div>
    </div>
  );
}

export function AppLayout() {
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const { health, loading, error } = useHealth();
  const location = useLocation();

  const currentNav = React.useMemo(() => {
    return (
      NAV_ITEMS.find((item) =>
        item.to === '/' ? location.pathname === '/' : location.pathname.startsWith(item.to)
      ) ?? NAV_ITEMS[0]
    );
  }, [location.pathname]);

  const llmMode = health?.llm_mode ? String(health.llm_mode).toLowerCase() : null;

  return (
    <div className="min-h-screen bg-slate-50 flex">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:flex lg:w-60 lg:flex-col z-30">
        <SidebarContent />
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
          <div
            className="fixed inset-0 bg-slate-900/40 backdrop-blur-[1px]"
            onClick={() => setMobileOpen(false)}
          />
          <div className="fixed inset-y-0 left-0 w-64 max-w-[85vw] shadow-elevated z-10 flex flex-col bg-white">
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              aria-label="Close navigation menu"
              className="absolute right-3 top-3 rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 z-20"
            >
              <X className="h-4 w-4" />
            </button>
            <SidebarContent onNavigate={() => setMobileOpen(false)} />
          </div>
        </div>
      )}

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0 lg:pl-60">
        {/* Top Bar */}
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-2 border-b border-slate-200 bg-white/95 backdrop-blur px-4 sm:px-6">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              className="lg:hidden rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="flex items-center gap-2 min-w-0">
              <span className="text-sm font-semibold text-slate-900 truncate">
                {currentNav.label}
              </span>
              {health?.tomorrow_date && (
                <span className="hidden md:inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-mono text-slate-600">
                  Target: {health.tomorrow_date}
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {/* Persistent Simulation Mode badge */}
            <div
              className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-[11px] font-medium text-amber-800"
              title="All calls and DTMF/speech inputs are simulated locally in the browser; no PSTN phone calls are placed."
            >
              <Radio className="h-3 w-3 shrink-0 text-amber-600" />
              <span className="hidden sm:inline">Simulation Mode — No Real Calls Placed</span>
              <span className="sm:hidden">Simulation Mode</span>
            </div>

            {/* Dynamic LLM Mode badge */}
            <div
              className={cn(
                'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium font-mono',
                error && 'border-rose-200 bg-rose-50 text-rose-700',
                !error && llmMode === 'gemini' && 'border-indigo-200 bg-indigo-50 text-indigo-700',
                !error && llmMode === 'mock' && 'border-slate-200 bg-slate-100 text-slate-700',
                !error && !llmMode && 'border-slate-200 bg-slate-50 text-slate-500'
              )}
              title={
                error
                  ? 'Backend API unreachable'
                  : health?.gemini_model
                    ? `Active model: ${health.gemini_model}`
                    : 'Active LLM adapter mode from /api/v1/health'
              }
            >
              <Cpu className="h-3 w-3 shrink-0" />
              {loading && !health ? (
                <span>LLM: ...</span>
              ) : error ? (
                <span>API Offline</span>
              ) : (
                <span>LLM: {llmMode || 'unknown'}</span>
              )}
            </div>
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 max-w-[1440px] w-full mx-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
