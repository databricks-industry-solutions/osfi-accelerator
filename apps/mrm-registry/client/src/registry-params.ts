import { sql } from '@databricks/appkit-ui/js';

export interface RegistryConfig {
  catalog: string;
  schema: string;
  /** False until the setup job has created the Genie space. */
  genieAvailable?: boolean;
}

/** Bind the registry location into every analytics query; null suspends the query. */
export function withRegistry<T extends object>(cfg: RegistryConfig | null, params: T | null) {
  if (!cfg || !params) return null;
  return { ...params, catalog: sql.string(cfg.catalog), schema: sql.string(cfg.schema) };
}
