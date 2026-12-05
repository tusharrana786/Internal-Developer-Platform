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
from app.services.docker import DockerError
from app.services.service import DuplicateServiceError, create_service


class CreateServiceTests(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        output = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(generator, "GENERATED_DIR", output))
        self.health = self.enterContext(patch("app.services.docker.wait_for_health"))
        self.run = self.enterContext(patch("app.services.docker.subprocess.run"))
        self.commands = []
        self.payload = CreateServiceRequest(name="auth-service", runtime="fastapi")

    def docker_response(self, argv, **options):
        self.commands.append(argv)
        command = argv[1]
        if command == "build":
            self.assertCountEqual(
                [file.name for file in Path(argv[-1]).iterdir()],
                ["Dockerfile", "main.py", "requirements.txt"],
            )
            self.assertTrue(options["check"])
        output = {"run": "container-id", "port": "127.0.0.1:49152"}.get(command, "")
        return subprocess.CompletedProcess(argv, 0, stdout=output)

    def test_builds_runs_checks_health_and_rejects_duplicate_before_docker(self):
        self.run.side_effect = self.docker_response
        result = create_service(self.db, self.payload)

        self.assertEqual(result["container_id"], "container-id")
        self.assertEqual(result["health_url"], "http://127.0.0.1:49152/health")
        self.assertEqual(self.db.get(Service, result["id"]).name, self.payload.name)
        self.health.assert_called_once_with(49152)
        with self.assertRaises(DuplicateServiceError):
            create_service(self.db, self.payload)
        self.assertEqual([argv[1] for argv in self.commands], ["build", "run", "port"])
        self.assertIn("127.0.0.1::8000", self.commands[1])

    def test_failed_health_check_removes_container_and_rolls_back_for_retry(self):
        self.run.side_effect = self.docker_response
        self.health.side_effect = DockerError("Service did not become ready")

        with self.assertRaises(DockerError):
            create_service(self.db, self.payload)

        self.assertIsNone(self.db.scalar(select(Service)))
        self.assertEqual([argv[1] for argv in self.commands], ["build", "run", "port", "rm", "image"])
        self.assertEqual(self.commands[3][-1], self.commands[1][4])
        self.assertEqual(self.commands[4][-1], self.commands[0][-2])
        self.health.side_effect = None
        self.assertEqual(create_service(self.db, self.payload)["name"], self.payload.name)
