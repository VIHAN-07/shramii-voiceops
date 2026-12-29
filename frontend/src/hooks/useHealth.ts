import * as React from 'react';
import { api } from '@/services/api';
import type { HealthResponse, ServiceStatus } from '@/types/api';

interface HealthContextValue {
  health: HealthResponse | null;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

const HealthContext = React.createContext<HealthContextValue>({
  health: null,
  loading: true,
  error: null,
  refresh: async () => {},
});

export function HealthProvider({ children }: { children: React.ReactNode }) {
  const [health, setHealth] = React.useState<HealthResponse | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const refresh = React.useCallback(async () => {
    try {
      const data = await api.getHealth();
      setHealth(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Health check failed');
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void refresh();
    const id = window.setInterval(() => {
      void refresh();
    }, 30000);
    return () => window.clearInterval(id);
  }, [refresh]);

  return React.createElement(
    HealthContext.Provider,
    { value: { health, loading, error, refresh } },
    children
  );
}

export function useHealth() {
  return React.useContext(HealthContext);
}

export function isServiceUp(val: ServiceStatus | string | boolean | undefined): boolean | null {
  if (val === undefined || val === null) return null;
  if (typeof val === 'boolean') return val;
  if (typeof val === 'string') {
    const lower = val.toLowerCase();
    if (['ok', 'healthy', 'connected', 'up', 'ready', 'enabled'].includes(lower)) return true;
    if (['error', 'down', 'offline', 'disconnected', 'unavailable', 'disabled'].includes(lower)) {
      return false;
    }
    return null;
  }
  if (typeof val === 'object') {
    if (typeof val.ok === 'boolean') return val.ok;
    if (typeof val.connected === 'boolean') return val.connected;
    if (typeof val.status === 'string') return isServiceUp(val.status);
  }
  return null;
}
