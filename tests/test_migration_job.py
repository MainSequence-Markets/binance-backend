from __future__ import annotations

import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from src.jobs import migrate_binance_connectors as job
from src.portfolios.interpolated_prices_setup import DeploymentInterpolatedPricesPlan

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = PROJECT_ROOT / ".mainsequence" / "workflows"
DYNAMIC_PROVIDER = "src.portfolios.interpolated_prices_migration:migration"
PROVIDER_ENV = {
    "BINANCE_PORTFOLIO_SOURCE_TIME_INDEX_META_TABLE_UID": "source-uid",
    "BINANCE_PORTFOLIO_SOURCE_CADENCE": "1d",
    "BINANCE_PORTFOLIO_UPSAMPLE_FREQUENCY": "1d",
    "BINANCE_PORTFOLIO_INTERPOLATION_RULE": "ffill",
}


def _result(revision: str, *, migrated: bool) -> dict:
    return {"revision": revision, "migrated": migrated, "data_source_uid": "data-source-uid"}


class MigrationJobTests(unittest.TestCase):
    def _run(self, plan: DeploymentInterpolatedPricesPlan, upgrade_side_effect):
        calls: list[tuple[str, str | None]] = []

        def upgrade(provider: str):
            calls.append(
                (provider, os.environ.get("BINANCE_PORTFOLIO_SOURCE_TIME_INDEX_META_TABLE_UID"))
            )
            return upgrade_side_effect(provider)

        output = io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=False),
            patch.object(job, "upgrade_application", side_effect=upgrade),
            patch.object(job, "plan_deployment_interpolated_prices_migration", return_value=plan),
            redirect_stdout(output),
        ):
            for name in PROVIDER_ENV:
                os.environ.pop(name, None)
            exit_code = job.main()
        return exit_code, calls, output.getvalue().splitlines()

    def test_applies_the_project_provider_then_the_configured_dynamic_provider(self) -> None:
        plan = DeploymentInterpolatedPricesPlan(
            provider_env=PROVIDER_ENV, table_name="ms_markets__interpolated_prices__t_abc"
        )
        exit_code, calls, lines = self._run(
            plan,
            lambda provider: _result("0016", migrated=provider == job.PROJECT_PROVIDER),
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            calls,
            [("src.migrations:migration", None), (DYNAMIC_PROVIDER, "source-uid")],
        )
        self.assertEqual(
            lines,
            [
                "src.migrations:migration: 0016 (migrated) on data-source-uid",
                f"{DYNAMIC_PROVIDER}: 0016 (already current) on data-source-uid",
            ],
        )

    def test_skips_the_dynamic_provider_without_a_revision_and_prints_how_to_author_it(
        self,
    ) -> None:
        plan = DeploymentInterpolatedPricesPlan(
            provider_env=PROVIDER_ENV,
            table_name="ms_markets__interpolated_prices__t_abc",
            skip_reason="no committed revision creates ms_markets__interpolated_prices__t_abc",
        )
        exit_code, calls, lines = self._run(plan, lambda provider: _result("0016", migrated=False))

        self.assertEqual(exit_code, 0)
        self.assertEqual(calls, [("src.migrations:migration", None)])
        self.assertEqual(len(lines), 2)
        self.assertEqual(
            lines[0], "src.migrations:migration: 0016 (already current) on data-source-uid"
        )
        self.assertTrue(lines[1].startswith(f"{DYNAMIC_PROVIDER}: skipped (no committed revision"))
        self.assertIn("BINANCE_PORTFOLIO_SOURCE_TIME_INDEX_META_TABLE_UID=source-uid", lines[1])
        self.assertIn(
            f"metatables --local migrations revision --provider {DYNAMIC_PROVIDER}", lines[1]
        )

    def test_skip_without_a_resolved_source_prints_only_the_reason(self) -> None:
        plan = DeploymentInterpolatedPricesPlan(
            provider_env={},
            table_name=None,
            skip_reason="source bars table binance_connectors__barstrd_1d is not registered",
        )
        _, _, lines = self._run(plan, lambda provider: _result("0016", migrated=False))

        self.assertEqual(
            lines[1],
            f"{DYNAMIC_PROVIDER}: skipped "
            "(source bars table binance_connectors__barstrd_1d is not registered)",
        )

    def test_a_failed_project_migration_fails_the_job_before_the_dynamic_provider(self) -> None:
        def fail(provider: str):
            raise RuntimeError("finalization failed")

        with (
            patch.object(job, "upgrade_application", side_effect=fail) as upgrade,
            patch.object(job, "plan_deployment_interpolated_prices_migration") as plan,
            self.assertRaisesRegex(RuntimeError, "finalization failed"),
        ):
            job.main()

        upgrade.assert_called_once_with("src.migrations:migration")
        plan.assert_not_called()

    def test_job_applies_only_providers_this_repository_owns(self) -> None:
        source = Path(job.__file__).read_text()
        code = source.split('"""', 2)[2]

        self.assertNotIn("msm_migrations", code)
        self.assertNotIn("msm.migrations", code)
        self.assertNotIn("active_scoped_provider", code)


class DeploymentWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.document = yaml.safe_load(
            (WORKFLOWS / "binance-connectors-api.yaml").read_text(encoding="utf-8")
        )
        self.resources = {item["key"]: item for item in self.document["resources"]}

    def test_api_workflow_uses_api_3_0_0_with_the_existing_release_key(self) -> None:
        self.assertEqual(self.document["api_version"], "3.0.0")
        self.assertEqual(self.document["name"], "binance-connectors-api")
        api = self.resources["binance-connectors-api"]
        self.assertEqual(api["kind"], "fastapi")
        self.assertEqual(api["spec"]["source_path"], "api/app/main.py")
        self.assertNotIn("resource_uid", api["spec"])
        self.assertNotIn("release_kind", api["spec"])
        for resource in self.document["resources"]:
            self.assertIn(resource["kind"], {"job", "fastapi", "static_site", "harness_agent"})

    def test_migration_job_runs_the_job_script_with_the_api_redeployment_policy(self) -> None:
        migrate = self.resources["migrate-binance-connectors"]
        self.assertEqual(migrate["kind"], "job")
        self.assertEqual(
            migrate["spec"]["execution_path"], "src/jobs/migrate_binance_connectors.py"
        )
        self.assertTrue((PROJECT_ROOT / migrate["spec"]["execution_path"]).is_file())
        job_policy = migrate["spec"]["automatic_redeployment"]
        api_policy = self.resources["binance-connectors-api"]["spec"]["automatic_redeployment"]
        self.assertIs(job_policy["enabled"], True)
        self.assertEqual(job_policy.get("tag_regex"), api_policy.get("tag_regex"))

    def test_api_deployment_waits_for_the_migration_job_from_its_own_image(self) -> None:
        steps = self.document["execution"]["steps"]
        self.assertEqual(
            steps,
            {
                "image": {"prepare_image": "binance-connectors-api"},
                "migrate": {
                    "run_job": "migrate-binance-connectors",
                    "image_from": "image",
                    "needs": ["image"],
                },
                "deploy_api": {
                    "deploy": "binance-connectors-api",
                    "image_from": "image",
                    "needs": ["migrate"],
                },
            },
        )

    def test_every_graph_target_admits_every_push(self) -> None:
        # The backend runs a connected group only when each of its targets admits the push, so a
        # target whose promotion is disabled would hold back the API after its first push.
        referenced = {
            value
            for step in self.document["execution"]["steps"].values()
            for operation, value in step.items()
            if operation in {"prepare_image", "run_job", "deploy"}
        }
        self.assertEqual(referenced, {"binance-connectors-api", "migrate-binance-connectors"})
        for key in referenced:
            policy = self.resources[key]["spec"]["automatic_redeployment"]
            self.assertEqual(policy, {"enabled": True, "tag_regex": None}, key)

    def test_every_workload_declares_reader_on_the_metatables_branch(self) -> None:
        # Every workload but the migration Job also calls the Markets API (ms-markets ADR 0047),
        # which it finds with reader on the MainSequenceMarkets branch.
        for key, resource in self.resources.items():
            expected = [{"repository": "MetaTables", "policy": "reader"}]
            if key != "migrate-binance-connectors":
                expected.append({"repository": "MainSequenceMarkets", "policy": "reader"})
            self.assertEqual(resource["access"]["branches"], expected, key)
            self.assertNotIn("branch", resource["access"], key)

    def test_api_may_start_the_jobs_it_dispatches_and_no_others(self) -> None:
        from src.operations.portfolio_jobs import JOB_SPECS

        api_access = self.resources["binance-connectors-api"]["access"]
        self.assertEqual(
            api_access["resources"],
            [{"key": spec.workflow_key, "policy": "runner"} for spec in JOB_SPECS.values()],
        )
        for key, resource in self.resources.items():
            if key != "binance-connectors-api":
                self.assertNotIn("resources", resource["access"], key)
            self.assertNotIn("acts_for_requester", resource, key)

    def test_the_api_workflow_is_the_only_workflow_file(self) -> None:
        files = sorted(
            path.name
            for path in WORKFLOWS.iterdir()
            if path.is_file() and path.suffix.lower() in {".yaml", ".yml"}
        )
        self.assertEqual(files, ["binance-connectors-api.yaml"])
        keys = [item["key"] for item in self.document["resources"]]
        self.assertEqual(
            keys,
            [
                "binance-connectors-api",
                "migrate-binance-connectors",
                "migrate-binance-credentials",
                "binance-bars-update",
                "binance-market-cap-signal",
                "binance-market-cap-portfolio",
            ],
        )

    def test_only_credential_readers_hold_the_data_key_secret(self) -> None:
        # ADR 0021: the API and the one-off credential migration write or read the encrypted
        # credential columns, so they alone declare the keyring Secret. Nothing declares a
        # per-account Secret; those were data granted by hand under ADR 0020.
        grant = [{"name": "BINANCE_CONNECTORS_DATA_KEY", "policy": "value_reader"}]
        for key, resource in self.resources.items():
            if key in {"binance-connectors-api", "migrate-binance-credentials"}:
                self.assertEqual(resource["access"]["secrets"], grant, key)
            else:
                self.assertNotIn("secrets", resource["access"], key)

    def test_credential_migration_job_is_manual_and_outside_the_deployment_graph(self) -> None:
        job = self.resources["migrate-binance-credentials"]
        self.assertEqual(job["kind"], "job")
        self.assertEqual(job["spec"]["execution_path"], "src/jobs/migrate_binance_credentials.py")
        self.assertTrue((PROJECT_ROOT / job["spec"]["execution_path"]).is_file())
        self.assertNotIn("task_schedule", job["spec"])
        referenced = {
            value
            for step in self.document["execution"]["steps"].values()
            for operation, value in step.items()
            if operation in {"prepare_image", "run_job", "deploy"}
        }
        self.assertNotIn("migrate-binance-credentials", referenced)

    def test_every_api_and_agent_deployment_waits_for_the_migration_job(self) -> None:
        steps = self.document["execution"]["steps"]
        for key, resource in self.resources.items():
            if resource["kind"] not in {"fastapi", "harness_agent"}:
                continue
            deploy = [name for name, step in steps.items() if step.get("deploy") == key]
            self.assertEqual(len(deploy), 1, key)
            ancestors, pending = set(), list(steps[deploy[0]].get("needs", []))
            while pending:
                name = pending.pop()
                if name not in ancestors:
                    ancestors.add(name)
                    pending.extend(steps[name].get("needs", []))
            self.assertIn("migrate", ancestors, key)

    def test_bars_job_lives_in_the_api_workflow_outside_the_deployment_graph(self) -> None:
        bars = self.resources["binance-bars-update"]
        self.assertEqual(bars["kind"], "job")
        self.assertEqual(
            bars["spec"],
            {
                "name": "Binance Bars Update",
                "description": (
                    "Execute a Binance OHLCV bar update selected by per-run CLI arguments."
                ),
                "execution_path": "src/cli/run_bars_datanode_entry.py",
                "cpu_request": "1",
                "memory_request": "4",
                "max_runtime_seconds": 7200,
                "spot": False,
                "automatic_redeployment": {"enabled": False, "tag_regex": None},
            },
        )
        self.assertTrue((PROJECT_ROOT / bars["spec"]["execution_path"]).is_file())
        referenced = {
            value
            for step in self.document["execution"]["steps"].values()
            for operation, value in step.items()
            if operation in {"prepare_image", "run_job", "deploy"}
        }
        self.assertNotIn("binance-bars-update", referenced)

    def test_configuration_jobs_run_daily_outside_the_deployment_graph(self) -> None:
        # A step would tie their promotion to the API's connected group without holding their
        # image back until the migration ends, so they promote with every push on their own.
        from src.operations.portfolio_jobs import JOB_SPECS, SCHEDULED_ARGUMENT

        referenced = {
            value
            for step in self.document["execution"]["steps"].values()
            for operation, value in step.items()
            if operation in {"prepare_image", "run_job", "deploy"}
        }
        expressions = {"signal": "30 0 * * *", "portfolio": "0 2 * * *"}
        for kind, spec in JOB_SPECS.items():
            resource = self.resources[spec.workflow_key]
            self.assertEqual(resource["kind"], "job")
            declared = resource["spec"]
            self.assertEqual(declared["name"], spec.name)
            self.assertEqual(declared["execution_path"], spec.execution_path)
            self.assertTrue((PROJECT_ROOT / spec.execution_path).is_file())
            self.assertEqual(declared["scheduled_command_args"], [SCHEDULED_ARGUMENT])
            self.assertEqual(
                declared["task_schedule"],
                {"schedule": {"type": "crontab", "expression": expressions[kind], "timezone": "UTC"}},
            )
            self.assertEqual(declared["automatic_redeployment"], {"enabled": True, "tag_regex": None})
            self.assertNotIn(spec.workflow_key, referenced)


if __name__ == "__main__":
    unittest.main()
