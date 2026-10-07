import { useEffect, useState, type ReactNode } from 'react';
import { RegistryConfigContext } from './registry-context';
import type { RegistryConfig } from './registry-params';

export function RegistryConfigProvider({ children }: { children: ReactNode }) {
  const [cfg, setCfg] = useState<RegistryConfig | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    fetch('/api/registry-config')
      .then(async (r) => {
        const body = (await r.json()) as RegistryConfig & { error?: string };
        if (!r.ok) throw new Error(body.error ?? `HTTP ${r.status}`);
        setCfg(body);
      })
      .catch((e: Error) => setError(e.message));
  }, []);
  if (error) throw new Error(`Registry configuration unavailable: ${error}`);
  return <RegistryConfigContext.Provider value={cfg}>{children}</RegistryConfigContext.Provider>;
}
