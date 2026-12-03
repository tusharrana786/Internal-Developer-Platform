from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from pydantic import ValidationError

from app.services import generator


class GeneratorTests(TestCase):
    def test_rejects_invalid_names_before_writing(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "generated"
            with patch.object(generator, "GENERATED_DIR", output):
                for name in ("../outside", "..\\outside", "C:\\outside", "con", "x\n", "x" * 64):
                    with self.subTest(name=name), self.assertRaises(ValidationError):
                        generator.generate_fastapi_service(name)
            self.assertFalse(output.exists())

    def test_regeneration_preserves_other_files_and_publishes_expected_zip(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            with patch.object(generator, "GENERATED_DIR", output):
                archive = generator.generate_fastapi_service("auth-service")
                extra_file = output / "auth-service" / "notes.txt"
                extra_file.write_text("Keep this file", encoding="utf-8")
                self.assertEqual(generator.generate_fastapi_service("auth-service"), archive)
                self.assertEqual(extra_file.read_text(encoding="utf-8"), "Keep this file")
                with ZipFile(archive) as result:
                    self.assertIsNone(result.testzip())
                    self.assertCountEqual(result.namelist(), [
                        "auth-service/Dockerfile",
                        "auth-service/deployment.yaml",
                        "auth-service/main.py",
                        "auth-service/requirements.txt",
                        "auth-service/service.yaml",
                    ])
