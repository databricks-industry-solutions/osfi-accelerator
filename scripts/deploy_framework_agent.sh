#!/usr/bin/env bash
# Deploy the framework parse agent to Agent Bricks Runtime (a Databricks App) and attach the
# resources it needs: CAN_QUERY on the model endpoint and CAN_CONNECT_AND_CREATE on the Lakebase
# ledger database (resources/ledger.yml: add it to the bundle include and deploy it first).
#
#   scripts/deploy_framework_agent.sh <profile> <target> <llm_endpoint>
#
# Requires the Agent Bricks CLI: uv tool install databricks-agentbricks==0.11.0
# The deployment is an always-on app (Apps cannot scale to zero yet); pause it between uses with
#   agentbricks --profile <profile> deployments stop agent-bricks-osfi-fw-parser
set -euo pipefail

USAGE="usage: deploy_framework_agent.sh <profile> <target> <llm_endpoint> (no default model)"
PROFILE=${1:?$USAGE}
TARGET=${2:?$USAGE}
LLM=${3:?$USAGE}
NAME=osfi-fw-parser
APP=agent-bricks-${NAME}
PROJECT=osfi-mrm-ledger-${TARGET}
BRANCH=production
ROOT=$(cd "$(dirname "$0")/.." && pwd)

# Stage a self-contained copy: the agent plus the pure osfi_mrm.frameworks modules it imports.
STAGE=$(mktemp -d)/${NAME}
cp -R "${ROOT}/agents/framework-parser" "${STAGE}"
rm -rf "${STAGE}/.venv" "${STAGE}/osfi_mrm"
# The repo ignores the vendored copy; the staged deploy must include it (deploy honors .gitignore).
grep -v '^osfi_mrm/$' "${STAGE}/.gitignore" > "${STAGE}/.gitignore.tmp" || true
mv "${STAGE}/.gitignore.tmp" "${STAGE}/.gitignore"
mkdir -p "${STAGE}/osfi_mrm/frameworks"
cp "${ROOT}/src/osfi_mrm/__init__.py" "${ROOT}/src/osfi_mrm/config.py" "${STAGE}/osfi_mrm/"
for f in __init__.py contract.py parse.py idempotent.py ledger.py evaluate.py controls.yaml; do
  cp "${ROOT}/src/osfi_mrm/frameworks/${f}" "${STAGE}/osfi_mrm/frameworks/"
done
cat > "${STAGE}/app.yaml" <<YAML
command: ["uv", "run", "start-server"]
env:
  - name: LLM_ENDPOINT
    value: ${LLM}
  - name: LEDGER_PROJECT
    value: ${PROJECT}
  - name: LEDGER_BRANCH
    value: ${BRANCH}
YAML

# The ledger lives in the branch's default database (databricks_postgres).
DB=$(databricks postgres list-databases "projects/${PROJECT}/branches/${BRANCH}" \
       --profile "${PROFILE}" -o json | python3 -c '
import json, sys
dbs = json.load(sys.stdin)
dbs = dbs.get("databases", dbs) if isinstance(dbs, dict) else dbs
def pg_name(d):
    return (d.get("status") or {}).get("postgres_database") or (d.get("spec") or {}).get(
        "postgres_database") or d.get("postgres_database") or d["name"].rsplit("/", 1)[-1]
match = [d["name"] for d in dbs if pg_name(d) == "databricks_postgres"]
sys.exit("no databricks_postgres database on the ledger branch") if not match else print(match[0])')

attach_resources() {
  # Keep every existing resource (Agent Bricks owns some), add ours, replace by name.
  databricks apps get "${APP}" --profile "${PROFILE}" -o json | python3 -c "
import json, sys
app = json.load(sys.stdin)
ours = [
  {'name': 'osfi-llm', 'serving_endpoint': {'name': '${LLM}', 'permission': 'CAN_QUERY'}},
  {'name': 'osfi-ledger', 'postgres': {'branch': 'projects/${PROJECT}/branches/${BRANCH}',
                                       'database': '${DB}', 'permission': 'CAN_CONNECT_AND_CREATE'}},
]
names = {r['name'] for r in ours}
keep = [r for r in app.get('resources', []) if r.get('name') not in names]
print(json.dumps({'resources': keep + ours}))" > "${STAGE}/../resources.json"
  databricks apps update "${APP}" --json @"${STAGE}/../resources.json" --profile "${PROFILE}" >/dev/null
}

cd "${STAGE}"
if databricks apps get "${APP}" --profile "${PROFILE}" >/dev/null 2>&1; then
  attach_resources
  agentbricks --profile "${PROFILE}" deploy "${NAME}"
else
  # First deploy creates the app; attach resources, then redeploy so they take effect.
  agentbricks --profile "${PROFILE}" deploy "${NAME}"
  attach_resources
  agentbricks --profile "${PROFILE}" deploy "${NAME}"
fi
echo "Deployed ${APP}: $(databricks apps get "${APP}" --profile "${PROFILE}" -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["url"])')"
