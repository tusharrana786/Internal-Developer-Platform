from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import yaml

from app.services.github import GitHubProvisioner, RepositoryError, RepositoryExistsError
from app.services import generator


class GitHubProvisioningTests(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(generator, "GENERATED_DIR", directory))
        self.archive = generator.generate_fastapi_service("test-lets")
        self.github = GitHubProvisioner("demo-org", "example-token")
        self.workload = {
            "context": "kind-idp-cluster",
            "namespace": "idp-example",
            "deployment_name": "test-lets",
        }
        self.request = self.enterContext(patch.object(self.github, "request"))
        self.git = self.enterContext(patch("app.services.github.run_git"))

    def test_private_repository_gets_scaffold_and_targeted_workflow(self):
        with self.github.provision("test-lets", self.archive, "idp-cluster", self.workload) as url:
            self.assertEqual(url, "https://github.com/demo-org/test-lets")
            staging, *push = self.git.call_args.args
            self.assertEqual(push, ["push", f"{url}.git", "main:main"])
            self.assertTrue((staging / "Dockerfile").is_file())
            text = (staging / ".github" / "workflows" / "deploy.yml").read_text()
            self.assertNotIn("example-token", text)
            workflow = yaml.load(text, Loader=yaml.BaseLoader)
            self.assertEqual(workflow["on"]["push"]["branches"], ["main"])
            deploy = workflow["jobs"]["deploy"]
            self.assertEqual(deploy["needs"], "publish")
            self.assertEqual(deploy["runs-on"], ["self-hosted", "Windows", "kind-local"])
            self.assertEqual(deploy["env"]["KUBE_NAMESPACE"], "idp-example")
            self.assertEqual(deploy["env"]["KUBE_CONTEXT"], "kind-idp-cluster")
            self.assertEqual(deploy["env"]["KIND_CLUSTER"], "idp-cluster")
        self.request.assert_called_once_with("POST", "orgs/demo-org/repos", {"name": "test-lets", "private": True})

    def test_existing_repository_is_never_pushed_to_or_deleted(self):
        self.request.side_effect = RepositoryExistsError()
        with self.assertRaises(RepositoryExistsError):
            with self.github.provision("test-lets", self.archive, "idp-cluster", self.workload):
                self.fail("An existing repository was accepted")
        self.assertEqual(self.request.call_count, 1)
        self.assertEqual(self.git.call_count, 3)

    def test_failed_initial_push_removes_new_repository(self):
        self.git.side_effect = [None, None, None, RepositoryError()]
        with self.assertRaises(RepositoryError):
            with self.github.provision("test-lets", self.archive, "idp-cluster", self.workload):
                self.fail("A failed push was accepted")
        self.assertEqual(self.request.call_args.args, ("DELETE", "repos/demo-org/test-lets"))
