"""Project statements take their DataSource from the MetaTables API runtime.

Product code never selects a DataSource: ``msm.start_engine(...)`` builds a
``MarketsRepositoryContext`` whose ``data_source_uid`` is ``None``. Since
``mainsequence-metatable`` 0.1.6 the compiler then reads the DataSource UID and the SQL dialect
together from the runtime of the Environment-selected MetaTables API
(``RuntimeContext.require_data_source_uid()`` / ``require_sql_dialect()``) and raises
``metatables.DataSourceResolutionError`` when that runtime has no usable DataSource. These tests
serve such a runtime offline and drive project listings through the real compiler.
"""

from __future__ import annotations

from types import SimpleNamespace

import msm.bootstrap
import msm.repositories.base
import pytest
from msm.repositories.base import MarketsRepositoryContext

import metatables.runtime_context
from metatables import DataSourceResolutionError
from metatables.runtime_contract import RuntimeContext
from src.market_data import configurations
from src.universes import sources

RUNTIME_DATA_SOURCE_UID = "00000000-0000-0000-0000-000000000001"

PROJECT_LISTINGS = [
    pytest.param(configurations, "list_bar_configurations", id="bar-configurations"),
    pytest.param(sources, "list_universe_sources", id="universe-sources"),
]


def _runtime(**overrides) -> RuntimeContext:
    values = {
        "git_source": None,
        "dialect": "postgresql",
        "paramstyle": "pyformat",
        "data_source": {"uid": RUNTIME_DATA_SOURCE_UID},
        "default_schema": "public",
    }
    values.update(overrides)
    return RuntimeContext(**values)


def _compiled_listing_operations(monkeypatch, module, function_name, runtime) -> list:
    """Run one project listing against an offline runtime and return its compiled operations."""

    def get_runtime_context() -> RuntimeContext:
        # Like the real resolver, never hand out a runtime without a usable DataSource.
        runtime.require_data_source_uid()
        return runtime

    executed = []

    def execute_markets_operation(operation, *, context):
        executed.append(operation)
        return {"rows": []}

    monkeypatch.setattr(metatables.runtime_context, "get_runtime_context", get_runtime_context)
    monkeypatch.setattr(module, "_start_runtime", lambda: None)
    monkeypatch.setattr(
        msm.bootstrap,
        "resolve_runtime",
        lambda **_: SimpleNamespace(context=MarketsRepositoryContext()),
    )
    monkeypatch.setattr(
        msm.repositories.base,
        "execute_markets_operation",
        execute_markets_operation,
    )

    assert getattr(module, function_name)() == ([], 0)
    return executed


@pytest.mark.parametrize(("module", "function_name"), PROJECT_LISTINGS)
def test_listing_statements_compile_for_the_runtime_data_source(
    monkeypatch,
    module,
    function_name,
) -> None:
    operations = _compiled_listing_operations(monkeypatch, module, function_name, _runtime())

    assert len(operations) == 2  # page and count
    for operation in operations:
        assert operation.operation == "select"
        assert operation.data_source_uid == RUNTIME_DATA_SOURCE_UID
        assert operation.dialect == "postgresql"
        assert operation.statement.paramstyle == "pyformat"


@pytest.mark.parametrize(
    "runtime_overrides",
    [
        pytest.param({"data_source": None}, id="no-data-source"),
        pytest.param({"data_source": {"uid": " "}}, id="blank-data-source-uid"),
        pytest.param({"paramstyle": "named"}, id="inconsistent-sql-dialect"),
    ],
)
def test_unusable_runtime_data_source_raises_resolution_error(
    monkeypatch,
    runtime_overrides,
) -> None:
    with pytest.raises(DataSourceResolutionError):
        _compiled_listing_operations(
            monkeypatch,
            configurations,
            "list_bar_configurations",
            _runtime(**runtime_overrides),
        )
