"""Minimal stand-ins for MlflowClient / WorkspaceClient used by unit tests."""

from __future__ import annotations

import json
from types import SimpleNamespace as NS


def model_version(version, run_id, tags=None):
    return NS(version=str(version), run_id=run_id, tags=tags or {}, model_id=None, source=None)


def run(run_id, experiment_id, *, tags=None, tables=(), status="FINISHED"):
    inputs = [
        NS(dataset=NS(name=t, source=json.dumps({"delta_table_name": t}), source_type="delta"),
           tags=[])
        for t in tables
    ]
    return NS(
        info=NS(run_id=run_id, experiment_id=experiment_id, status=status),
        data=NS(tags=tags or {}, params={}, metrics={}),
        inputs=NS(dataset_inputs=inputs),
    )


class FakeClient:
    def __init__(self, models=None, versions=None, runs=None, experiments=None, page_size=None,
                 fail_on_page=None):
        # models: {full_name: {"tags": {...}, "aliases": {...}}}
        self.models = models or {}
        self.versions = versions or {}        # {full_name: [model_version(...)]}
        self.runs = runs or {}                # {run_id: run(...)}
        self.experiments = experiments or []  # [NS(experiment_id, name, tags)]
        self.experiment_filters: list[str] = []
        self.page_size, self.fail_on_page = page_size, fail_on_page
        self.page_tokens: list = []

    def get_registered_model(self, name):
        m = self.models[name]
        return NS(name=name, tags=m.get("tags", {}), aliases=m.get("aliases", {}))

    def get_model_version(self, name, version):
        return next(v for v in self.versions[name] if v.version == str(version))

    def search_model_versions(self, filter_string):
        name = filter_string.split("'")[1]
        return list(self.versions.get(name, []))

    def get_run(self, run_id):
        return self.runs[run_id]

    def search_experiments(self, filter_string=None, max_results=None, page_token=None, **_):
        """Pages like MlflowClient: a PagedList whose ``token`` is the next page (or None)."""
        from mlflow.store.entities.paged_list import PagedList

        self.experiment_filters.append(filter_string)
        self.page_tokens.append(page_token)
        page = int(page_token or 0)
        if self.fail_on_page == page:
            raise RuntimeError(f"search_experiments failed on page {page}")
        size = self.page_size or len(self.experiments) or 1
        items = self.experiments[page * size:(page + 1) * size]
        more = (page + 1) * size < len(self.experiments)
        return PagedList(items, str(page + 1) if more else None)

    def search_runs(self, experiment_ids, filter_string=None, order_by=None, max_results=None):
        rs = [r for r in self.runs.values()
              if r.info.experiment_id in experiment_ids and r.info.status == "FINISHED"]
        return rs[:max_results] if max_results else rs


class FakeW:
    def __init__(self, schemas=None, uc_models=None):
        # schemas: {catalog: [schema, ...]}; uc_models: {(catalog, schema): [full_name, ...]}
        self._schemas = schemas or {}
        self._uc_models = uc_models or {}
        self.schemas = NS(list=lambda catalog_name: [NS(name=s) for s in self._schemas.get(
            catalog_name, [])])
        self.registered_models = NS(list=lambda catalog_name, schema_name: [
            NS(full_name=n) for n in self._uc_models.get((catalog_name, schema_name), [])])


def experiment(experiment_id, name, tags=None):
    return NS(experiment_id=experiment_id, name=name, tags=tags or {})
