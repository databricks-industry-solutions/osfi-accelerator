/**
 * Resolve the Genie space id recorded on the registry schema by the setup job.
 *
 * The space cannot be a bundle resource (it needs the registry tables to exist first), so setup
 * records its id as a Unity Catalog schema property and the app reads it at startup.
 */

/** Schema property written by setup (must match GENIE_SPACE_PROPERTY in osfi_mrm.registry.ownership). */
export const GENIE_SPACE_PROPERTY = 'osfi_mrm.genie_space_id';

export interface SchemaLike {
  properties?: Record<string, string>;
}

/** Pure: pick the space id out of a Unity Catalog schema payload; undefined when not recorded. */
export function spaceIdFromSchema(schema: SchemaLike | null | undefined): string | undefined {
  const id = schema?.properties?.[GENIE_SPACE_PROPERTY];
  return id ? id : undefined;
}

/** Fetch the registry schema (as the app service principal) and return the recorded space id, if any. */
export async function resolveGenieSpaceId(
  catalog: string,
  schema: string,
  getSchema: (fullName: string) => Promise<SchemaLike>
): Promise<string | undefined> {
  try {
    return spaceIdFromSchema(await getSchema(`${catalog}.${schema}`));
  } catch (err) {
    console.warn(`Could not read ${catalog}.${schema} to resolve the Genie space:`, err);
    return undefined;
  }
}

/** Env var the AppKit genie plugin's manifest declares as its required `genie_space` resource. */
export const GENIE_SPACE_ENV = 'DATABRICKS_GENIE_SPACE_ID';

/**
 * Publish the resolved space id where the genie plugin's resource validation looks for it.
 *
 * AppKit validates every registered plugin's required resources from environment variables at
 * startup and, in production, refuses to start when one is missing. The space is not a bundle app
 * resource, so the bundle never sets this variable; the app sets it from the schema property.
 */
export function exportGenieSpaceEnv(
  spaceId: string | undefined,
  env: Record<string, string | undefined> = process.env
): void {
  if (spaceId) env[GENIE_SPACE_ENV] = spaceId;
}
