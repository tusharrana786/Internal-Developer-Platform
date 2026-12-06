import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.database import Base
from app.models.service import Service
from app.schemas.service import CreateServiceRequest
from app.services import generator
from app.services.kubernetes import WorkloadError
from app.services.service import DuplicateServiceError, create_service


class CreateServiceTests(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        output = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(generator, "GENERATED_DIR", output))
        self.run = self.enterContext(patch("app.services.kubernetes.subprocess.run"))
        self.run.side_effect = self.command_response
        self.fail_on = None
        self.manifests = {}
        self.payload = CreateServiceRequest(name="auth-service", runtime="fastapi")

    def command_response(self, argv, **options):
        if argv[:2] == ("docker", "build"):
            self.assertCountEqual(
                [file.name for file in Path(argv[-1]).iterdir()],
                ["Dockerfile", "main.py", "requirements.txt"],
            )
        self.assertTrue(options["check"])
        if "apply" in argv:
            self.manifests = {
                Path(path).name: Path(path).read_text()
                for flag, path in zip(argv, argv[1:]) if flag == "-f"
            }
        if self.fail_on in argv:
            raise subprocess.CalledProcessError(1, argv, stderr="Mock failure")
        return subprocess.CompletedProcess(argv, 0)

    def test_builds_loads_applies_and_waits_before_committing(self):
        result = create_service(self.db, self.payload, "dev")
        namespace = result["namespace"]
        image = result["image"]
        kubectl = ("kubectl", "--context=kind-dev")
        scoped = (*kubectl, f"--namespace={namespace}")
        self.assertEqual(result["context"], "kind-dev")
        self.assertEqual(result["deployment_name"], "auth-service")
        self.assertEqual(result["service_name"], "auth-service")
        self.assertEqual(self.db.get(Service, result["id"]).name, self.payload.name)
        ready, build, load, create, apply, rollout = [call.args[0] for call in self.run.call_args_list]
        self.assertEqual(ready, (*kubectl, "get", "--raw=/readyz"))
        self.assertEqual(build[:-1], ("docker", "build", "--tag", image))
        self.assertEqual(load, ("kind", "load", "docker-image", image, "--name=dev"))
        self.assertEqual(create, (*kubectl, "create", "namespace", namespace))
        self.assertEqual(apply[:4], (*scoped, "apply"))
        self.assertEqual(rollout, (*scoped, "rollout", "status", "deployment/auth-service", "--timeout=120s"))
        self.assertIn(f'image: "{image}"', self.manifests["deployment.yaml"])
        self.assertIn("path: /health", self.manifests["deployment.yaml"])
        for manifest in self.manifests.values():
            self.assertIn('app: "auth-service"', manifest)
        with self.assertRaises(DuplicateServiceError):
            create_service(self.db, self.payload, "dev")
        self.assertEqual(self.run.call_count, 6)

    def test_failed_apply_or_rollout_cleans_up_and_allows_retry(self):
        for operation in ("apply", "rollout"):
            with self.subTest(operation=operation):
                self.run.reset_mock()
                self.fail_on = operation
                with self.assertRaises(WorkloadError):
                    create_service(self.db, self.payload, "kind")

                self.assertIsNone(self.db.scalar(select(Service)))
                commands = [call.args[0] for call in self.run.call_args_list]
                self.assertEqual(
                    commands[-2],
                    ("kubectl", "--context=kind-kind", "delete", "namespace", commands[3][-1],
                     "--ignore-not-found", "--wait=false"),
                )
                self.assertEqual(commands[-1], ("docker", "image", "rm", commands[1][-2]))

        self.fail_on = None
        self.assertEqual(create_service(self.db, self.payload, "kind")["name"], self.payload.name)
