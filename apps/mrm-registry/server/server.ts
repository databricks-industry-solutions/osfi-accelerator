import { createApp, analytics, genie, server } from '@databricks/appkit';
import { WorkspaceClient } from '@databricks/sdk-experimental';
import { exportGenieSpaceEnv, resolveGenieSpaceId } from './genie-space';

const catalog = process.env.MRM_CATALOG;
const schema = process.env.MRM_REGISTRY_SCHEMA;

// Setup records the Genie space id on the registry schema; absent until setup has run.
const spaceId =
  catalog && schema
    ? await resolveGenieSpaceId(catalog, schema, (fullName) =>
        new WorkspaceClient({}).schemas.get({ full_name: fullName }),
      )
    : undefined;
// AppKit's startup validation requires the genie plugin's resource env var once the plugin is on.
exportGenieSpaceEnv(spaceId);

createApp({
  plugins: [
    analytics(),
    ...(spaceId ? [genie({ spaces: { default: spaceId } })] : []),
    server(),
  ],
  onPluginsReady(appkit) {
    appkit.server.extend((app) => {
      app.get('/api/registry-config', (_req, res) => {
        if (!catalog || !schema) {
          res.status(500).json({ error: 'MRM_CATALOG and MRM_REGISTRY_SCHEMA must be set' });
          return;
        }
        res.json({ catalog, schema, genieAvailable: !!spaceId });
      });
    });
  },
}).catch(console.error);
