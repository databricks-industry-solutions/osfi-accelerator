#!/bin/bash
#
# Remove the OSFI E-23 MRM accelerator from a workspace.
#
# 1. Runs the mrm_teardown job: deletes the serving endpoints, data-quality monitors and Genie
#    space the accelerator created at runtime, the experiment and monitoring folders under the
#    bundle folder, and drops the registry and samples schemas (only schemas carrying the
#    osfi_mrm.managed marker are touched).
# 2. Runs `databricks bundle destroy` to remove the jobs, the app and the bundle files.
#
# If teardown fails, the script stops before destroy: destroy removes the teardown job itself, so
# the runtime resources would be left behind with no job to clean them up. Pass --force to run
# destroy anyway.
#
# Usage: ./scripts/cleanup.sh [--force] --var catalog=<catalog> [--var warehouse_id=<id>] -p <profile>
# Every argument except --force is passed to the databricks bundle commands.

set -eo pipefail

FORCE=false
ARGS=()
for arg in "$@"; do
    if [[ "$arg" == "--force" ]]; then
        FORCE=true
    else
        ARGS+=("$arg")
    fi
done

info()  { echo "[INFO] $1"; }
warn()  { echo "[WARNING] $1"; }
error() { echo "[ERROR] $1" >&2; }

if ! command -v databricks &> /dev/null; then
    error "Databricks CLI is not installed or not in PATH"
    exit 1
fi

echo "OSFI E-23 MRM accelerator cleanup"
echo "================================="
info "Current deployment:"
databricks bundle summary "${ARGS[@]}"

echo ""
warn "This permanently deletes, for this bundle target:"
warn "  - the serving endpoints, data-quality monitors and Genie space the accelerator created"
warn "  - the experiments and monitoring folders under the bundle folder"
warn "  - the registry and samples schemas (only if marked osfi_mrm.managed) and all their tables"
warn "  - the accelerator's jobs, the mrm-registry app and the bundle files"
echo ""

read -r -p "Remove the OSFI MRM accelerator? (y/N): " REPLY || REPLY=""
if [[ ! "$REPLY" =~ ^[Yy]$ ]]; then
    info "Cleanup cancelled"
    exit 0
fi

info "Running the mrm_teardown job..."
if ! databricks bundle run mrm_teardown "${ARGS[@]}"; then
    if [[ "$FORCE" == true ]]; then
        warn "mrm_teardown failed; continuing with bundle destroy because --force was given."
        warn "Runtime resources (endpoints, monitors, Genie space, schemas) may be left behind."
    else
        error "mrm_teardown failed (it may have partly run); bundle destroy was not run."
        error "Fix the error and re-run this script (teardown is safe to re-run), or pass --force"
        error "to destroy the bundle anyway (runtime resources may be left behind)."
        exit 1
    fi
fi

info "Destroying the bundle (jobs, app, bundle files)..."
# The confirmation above already covered this, and destroy cannot prompt without a TTY.
if ! databricks bundle destroy --auto-approve "${ARGS[@]}"; then
    error "databricks bundle destroy failed"
    exit 1
fi

info "OSFI MRM accelerator removed."
