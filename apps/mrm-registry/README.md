# mrm-registry

Read-only Databricks App (AppKit, TypeScript/React) over the OSFI E-23 MRM registry tables.
It never writes to the catalog.

## What it shows

| View | Content |
|---|---|
| **Overview** | KPI tiles, gap-severity and gap-dimension charts, per-model scorecard |
| **Model detail** | Inventory, E-23 gap findings, lineage edges and monitoring evidence for one model |
| **E-23 coverage** | How each E-23 principle is (or is not) evidenced by the platform |
| **Ask MRM** | Embedded Genie assistant over the registry tables |

Every KPI and field has a data-provenance hover showing its source system and object.

## Deployment and configuration

The app is deployed by the root Databricks Asset Bundle (`resources/app.yml`); there is no
`app.yaml`. The bundle supplies, as environment variables:

- `DATABRICKS_WAREHOUSE_ID` - the SQL warehouse (app resource `sql-warehouse`, `CAN_USE`).
- `MRM_CATALOG` / `MRM_REGISTRY_SCHEMA` - the registry location. No catalog or schema name is
  hard-coded: every query in `config/queries/*.obo.sql` binds `:catalog` / `:schema` via
  `IDENTIFIER(...)`, and the client fetches both from `GET /api/registry-config`.

### Query authorization (on-behalf-of)

Analytics queries run **on behalf of the signed-in user**, not the app service principal. Every
query file uses the `.obo.sql` suffix, which AppKit executes with the user's forwarded token
(`user_api_scopes: sql`); a `*.test.ts` contract test fails the build if a non-OBO analytics query
is ever added. As a result access is bounded by each viewer's own Unity Catalog grants, so a user
only sees the models and evidence they are already entitled to read.

**Viewers therefore need `USE CATALOG`, `USE SCHEMA`, and `SELECT` on the registry schema**
(and `CAN_RUN` on the Genie space - see below). The app service principal needs only enough access
to read the Genie space id from the schema property at startup; it is no longer the read path for
registry data.

### Genie

The Genie space is created by the setup job (it needs the registry tables to exist first), which
records its id as the schema property `osfi_mrm.genie_space_id` and grants the app principal
`CAN_RUN`. At startup `server/server.ts` reads that property from the registry schema using the
app's service principal and configures the Genie plugin with it. If the property is absent the app
still starts, `/api/registry-config` reports `genieAvailable: false`, and the Ask tab shows
"Genie space not set up yet - run the setup job".

Genie runs on behalf of the signed-in user (`user_api_scopes: dashboards.genie`), so **viewers need
`CAN_RUN` on the Genie space** (the space owner can share it with them) in addition to `SELECT` on
the registry tables.

## Local development

```bash
cp .env.example .env   # set DATABRICKS_WAREHOUSE_ID, MRM_CATALOG, MRM_REGISTRY_SCHEMA
npm ci && npm run dev
```

Locally the server also resolves the Genie space from the registry schema property
`osfi_mrm.genie_space_id` written by the setup job, so the setup job must have run and your
credentials must be able to read that schema; otherwise the Ask tab reports the space is not set up.

## Regenerating query types

After changing a query under `config/queries/`, run `npm run typegen` and commit the result in
`shared/appkit-types`. Production builds use the committed types.

## Tests

```bash
npx vitest run        # unit tests
npm run typecheck && npm run lint && npm run build:client
APP_URL=<your app url> npx playwright test   # smoke tests against a deployed app
```
