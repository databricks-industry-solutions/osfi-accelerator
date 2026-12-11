"""The HTTP write path checks the caller and commits only a complete workflow."""
from contextlib import contextmanager

import pytest
from mrm_app.sql import StatementError

from tests.unit.app.fakes import FakeExecutor, as_user, make_app
from tests.unit.app.test_signoff import body, responses


@pytest.mark.parametrize('failure', [False, True])
def test_decision_uses_bound_workflow_and_propagates_rollback(monkeypatch, failure):
    reads = FakeExecutor(responses())
    writes = reads.as_writer()
    events = []
    if failure:
        reads.responses['INSERT_SIGNOFF'] = StatementError('injected failure', '40001')

    @contextmanager
    def transaction():
        events.append('begin')
        try:
            yield reads, writes
        except Exception:
            events.append('rollback')
            raise
        else:
            events.append('commit')

    monkeypatch.setattr('mrm_app.routes.signoff_workflow', transaction)
    response = make_app(FakeExecutor()).test_client().post(
        '/api/signoff/decisions', headers=as_user('reviewer-one'), json=body()
    )
    assert response.status_code == (409 if failure else 201), response.get_json()
    assert events == ['begin', 'rollback' if failure else 'commit']
    assert any(name == 'WHOAMI' for name, _ in reads.calls)
    assert any(name == 'INSERT_SIGNOFF' for name, _ in reads.writes)
