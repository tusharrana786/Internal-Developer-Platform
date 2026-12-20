import subprocess
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from kubernetes import client
from kubernetes.client.exceptions import ApiException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.database import Base
from app.models.service import Service
from app.schemas.service import CreateServiceRequest
from app.services import generator
from app.services.github import GitHubProvisioner, RepositoryError
from app.services.kubernetes import DeploymentNotFoundError, WorkloadError, environment_variable_names, save_environment_variables
from app.services.service import DuplicateServiceError, create_service, get_service_logs, list_services, scale_service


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
        self.load_client = self.enterContext(patch("kubernetes.config.new_client_from_config"))
        self.apps = self.enterContext(patch("kubernetes.client.AppsV1Api")).return_value
        self.core = self.enterContext(patch("kubernetes.client.CoreV1Api")).return_value
        self.hpa = self.enterContext(patch("kubernetes.client.AutoscalingV2Api")).return_value
        self.networking = self.enterContext(patch("kubernetes.client.NetworkingV1Api")).return_value
        self.networking.read_namespaced_ingress.side_effect = ApiException(status=404)
        self.core.list_namespaced_pod.return_value = client.V1PodList(items=[])
        self.payload = CreateServiceRequest(name="auth-service", runtime="fastapi")

    def test_team_workload_does_not_own_namespace(self):
        self.db.info["scope"] = {"namespace": "idp-team-edge", "context": "kind-dev", "uid": "abc"}
        self.core.create_namespaced_service.side_effect = ApiException(status=403)
        with self.assertRaises(WorkloadError):
            create_service(self.db, self.payload, "dev")
        self.apps.delete_namespaced_deployment.assert_called_once()
        self.core.create_namespace.assert_not_called()
        self.core.delete_namespace.assert_not_called()
        self.core.create_namespaced_service.side_effect = None
        result = create_service(self.db, self.payload, "dev")
        self.assertEqual(result["namespace"], "idp-team-edge")
        self.assertIsNone(result["url"])
        self.networking.create_namespaced_ingress.assert_not_called()
        pod = self.apps.create_namespaced_deployment.call_args.args[1]["spec"]["template"]["spec"]
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertEqual(pod["serviceAccountName"], "workload")
        self.assertTrue((generator.GENERATED_DIR / "_teams/abc/auth-service.zip").exists())

    def test_autoscaling_provision_and_manual_guard(self):
        from app.services.kubernetes import ScalingConflict
        from unittest.mock import MagicMock

        payload = CreateServiceRequest(name="demo", runtime="fastapi", autoscaling={})
        result = create_service(self.db, payload, "dev")
        deployment = self.apps.create_namespaced_deployment.call_args.args[1]
        self.assertEqual(deployment["spec"]["replicas"], 2)
        container = deployment["spec"]["template"]["spec"]["containers"][0]
        self.assertEqual(container["resources"]["requests"]["cpu"], "200m")
        namespace, body = self.hpa.create_namespaced_horizontal_pod_autoscaler.call_args.args
        self.assertEqual(namespace, result["namespace"])
        self.assertEqual(body["spec"]["scaleTargetRef"]["name"], "demo")
        self.assertEqual(body["spec"]["metrics"][0]["resource"]["target"]["averageUtilization"], 70)
        item = MagicMock()
        item.spec.scale_target_ref.kind = "Deployment"
        item.spec.scale_target_ref.name = item.metadata.name = "demo"
        item.metadata.labels = body["metadata"]["labels"]
        self.hpa.list_namespaced_horizontal_pod_autoscaler.return_value.items = [item]
        with self.assertRaises(ScalingConflict):
            scale_service(self.db, result["id"], 5)
        self.apps.patch_namespaced_deployment_scale.assert_not_called()

    def test_invalid_autoscaling(self):
        for options in ({"min_replicas": 0}, {"min_replicas": 12}, {"target_cpu": 101}, {"max_replicas": True}):
            with self.assertRaises(ValueError):
                CreateServiceRequest(name="demo", runtime="fastapi", autoscaling=options)

    def command_response(self, argv, **options):
        if argv[:2] == ("docker", "build"):
            self.assertCountEqual(
                [file.name for file in Path(argv[-1]).iterdir()],
                ["Dockerfile", "main.py", "requirements.txt"],
            )
        self.assertTrue(options["check"])
        return subprocess.CompletedProcess(argv, 0, stdout="")

    def test_builds_loads_creates_and_records_pending_without_waiting(self):
        result = create_service(self.db, self.payload, "dev")
        namespace = result["namespace"]
        image = result["image"]
        name = self.payload.name

        self.assertEqual(result["context"], "kind-dev")
        self.assertEqual(result["deployment_name"], name)
        self.assertEqual(result["service_name"], name)
        self.assertEqual(result["status"], "Pending")
        self.assertEqual(self.db.get(Service, result["id"]).name, name)
        self.load_client.assert_called_once_with(context="kind-dev", persist_config=False)
        build, load = [call.args[0] for call in self.run.call_args_list]
        self.assertEqual(build[:-1], ("docker", "build", "--tag", image))
        self.assertEqual(load, ("kind", "load", "docker-image", image, "--name=dev"))

        self.assertEqual(self.core.create_namespace.call_args.args[0].metadata.name, namespace)
        deployment_namespace, deployment = self.apps.create_namespaced_deployment.call_args.args
        service_namespace, service = self.core.create_namespaced_service.call_args.args
        self.assertEqual(deployment_namespace, namespace)
        self.assertEqual(service_namespace, namespace)
        pod_template = deployment["spec"]["template"]
        container = pod_template["spec"]["containers"][0]
        self.assertEqual(container["image"], image)
        self.assertEqual(container["readinessProbe"]["httpGet"]["path"], "/health")
        self.assertEqual(deployment["spec"]["selector"]["matchLabels"], {"app": name})
        self.assertEqual(service["spec"]["selector"], {"app": name})
        self.assertEqual(pod_template["metadata"]["labels"], {"app": name, "idp-monitoring": "enabled"})
        self.assertIn({"name": "metrics", "containerPort": 9100}, container["ports"])
        self.assertEqual(len(service["spec"]["ports"]), 1)
        self.assertEqual(service["spec"]["ports"][0]["targetPort"], container["ports"][0]["containerPort"])
        ingress_namespace, ingress = self.networking.create_namespaced_ingress.call_args.args
        rule, = ingress["spec"]["rules"]
        self.assertEqual(ingress_namespace, namespace)
        self.assertEqual(ingress["metadata"]["name"], name)
        self.assertEqual(ingress["spec"]["ingressClassName"], "traefik")
        self.assertEqual(rule["host"], "auth-service.myplatform.local")
        self.assertEqual(rule["http"]["paths"], [{
            "path": "/",
            "pathType": "Prefix",
            "backend": {"service": {"name": name, "port": {"number": service["spec"]["ports"][0]["port"]}}},
        }])
        self.assertEqual(result["url"], "http://auth-service.myplatform.local")
        self.apps.read_namespaced_deployment.assert_not_called()
        with self.assertRaises(DuplicateServiceError):
            create_service(self.db, self.payload, "dev")
        self.assertEqual(self.run.call_count, 2)

    def test_failed_ingress_creation_cleans_up_and_allows_retry(self):
        self.networking.create_namespaced_ingress.side_effect = ApiException(status=500)
        with self.assertRaises(WorkloadError):
            create_service(self.db, self.payload, "kind")

        self.assertIsNone(self.db.scalar(select(Service)))
        namespace = self.core.create_namespace.call_args.args[0].metadata.name
        self.assertEqual(self.core.delete_namespace.call_args.args, (namespace,))
        commands = [call.args[0] for call in self.run.call_args_list]
        self.assertEqual(commands[-1], ("docker", "image", "rm", commands[0][-2]))

        self.networking.create_namespaced_ingress.side_effect = None
        self.assertEqual(create_service(self.db, self.payload, "kind")["name"], self.payload.name)

    def test_lists_url_only_when_ingress_exists(self):
        created = create_service(self.db, self.payload, "dev")
        self.apps.read_namespaced_deployment.return_value = client.V1Deployment(
            spec=client.V1DeploymentSpec(
                replicas=1, selector=client.V1LabelSelector(), template=client.V1PodTemplateSpec(),
            ),
        )
        self.assertIsNone(list_services(self.db)[0]["url"])
        self.networking.read_namespaced_ingress.side_effect = None
        self.networking.read_namespaced_ingress.return_value = client.V1Ingress(
            spec=client.V1IngressSpec(
                ingress_class_name="traefik",
                rules=[client.V1IngressRule(host="auth-service.myplatform.local")],
            ),
        )
        self.assertEqual(list_services(self.db)[0]["url"], created["url"])
        self.assertEqual(self.networking.read_namespaced_ingress.call_args.args, (
            self.payload.name, created["namespace"],
        ))

    def test_records_private_repository_with_workload(self):
        github = GitHubProvisioner("demo-org", "example-token")
        url = "https://github.com/demo-org/auth-service"
        with patch.object(github, "provision", return_value=nullcontext(url)) as provision:
            created = create_service(self.db, self.payload, "dev", github)
        workload = provision.call_args.args[-1]
        self.assertEqual(workload["namespace"], created["namespace"])
        self.assertEqual(created["repository_url"], url)
        self.assertEqual(self.db.get(Service, created["id"]).repository.url, url)

    def test_repository_failure_rolls_back_catalog_and_namespace(self):
        github = GitHubProvisioner("demo-org", "example-token")
        with patch.object(github, "provision", side_effect=RepositoryError):
            with self.assertRaises(RepositoryError):
                create_service(self.db, self.payload, "dev", github)
        self.assertIsNone(self.db.scalar(select(Service)))
        self.core.delete_namespace.assert_called_once()

    def test_creates_secret_and_configures_environment_without_values_in_deployment(self):
        self.core.patch_namespaced_secret.side_effect = ApiException(status=404)
        self.core.create_namespaced_secret.return_value = client.V1Secret(data={"JWT_SECRET": "ZGVtbw=="})

        names = save_environment_variables("kind-dev", "test-ns", "auth-service", {"JWT_SECRET": "demo"})

        self.assertEqual(names, ["JWT_SECRET"])
        namespace, secret = self.core.create_namespaced_secret.call_args.args
        self.assertEqual(namespace, "test-ns")
        self.assertEqual(secret.metadata.name, "idp-environment")
        self.assertEqual(secret.type, "Opaque")
        self.assertEqual(secret.data, {"JWT_SECRET": "ZGVtbw=="})
        deployment, namespace, patch_body = self.apps.patch_namespaced_deployment.call_args.args
        self.assertEqual((deployment, namespace), ("auth-service", "test-ns"))
        template = patch_body["spec"]["template"]
        entry = template["spec"]["containers"][0]["env"][0]
        self.assertEqual(entry["valueFrom"]["secretKeyRef"], {"name": "idp-environment", "key": "JWT_SECRET"})
        self.assertIsNone(entry["value"])
        self.assertIn("idp.local/environment-revision", template["metadata"]["annotations"])

    def test_updates_only_submitted_secret_keys_and_lists_names(self):
        secret = client.V1Secret(data={"DATABASE_URL": "dXJs", "JWT_SECRET": "bmV3"})
        self.core.patch_namespaced_secret.return_value = secret
        self.core.read_namespaced_secret.return_value = secret

        names = save_environment_variables("kind-dev", "test-ns", "auth-service", {"JWT_SECRET": "new"})

        self.assertEqual(names, ["DATABASE_URL", "JWT_SECRET"])
        self.assertEqual(self.core.patch_namespaced_secret.call_args.args[2], {"data": {"JWT_SECRET": "bmV3"}})
        self.core.create_namespaced_secret.assert_not_called()
        self.assertEqual(environment_variable_names("kind-dev", "test-ns", "auth-service"), names)

    def test_lists_live_status_with_saved_workload_reference(self):
        created = create_service(self.db, self.payload, "dev")
        self.db.add(Service(name="legacy-service", runtime="fastapi"))
        self.db.commit()
        deployment = client.V1Deployment(
            metadata=client.V1ObjectMeta(name=self.payload.name, generation=1),
            spec=client.V1DeploymentSpec(
                replicas=1,
                selector=client.V1LabelSelector(match_labels={"app": self.payload.name}),
                template=client.V1PodTemplateSpec(),
            ),
        )
        self.apps.read_namespaced_deployment.return_value = deployment

        tracked, legacy = list_services(self.db)
        self.assertEqual(tracked["status"], "Pending")
        self.assertEqual(tracked["namespace"], created["namespace"])
        self.assertEqual(legacy["status"], "Unknown")
        self.load_client.assert_called_with(context="kind-dev", persist_config=False)
        self.apps.read_namespaced_deployment.assert_called_with(
            self.payload.name, created["namespace"], _request_timeout=5,
        )
        self.core.list_namespaced_pod.assert_called_with(
            created["namespace"], label_selector=f"app={self.payload.name}", _request_timeout=5,
        )

        deployment.status = client.V1DeploymentStatus(
            observed_generation=1, replicas=1, updated_replicas=1, available_replicas=1,
        )
        self.assertEqual(list_services(self.db)[0]["status"], "Running")
        self.core.list_namespaced_pod.return_value.items.append(client.V1Pod(
            metadata=client.V1ObjectMeta(labels={"app": self.payload.name}),
            status=client.V1PodStatus(container_statuses=[client.V1ContainerStatus(
                name=self.payload.name, image=created["image"], image_id="image-id",
                ready=False, restart_count=2,
                state=client.V1ContainerState(
                    waiting=client.V1ContainerStateWaiting(reason="CrashLoopBackOff"),
                ),
            )]),
        ))
        self.assertEqual(list_services(self.db)[0]["status"], "CrashLoopBackOff")
        self.apps.read_namespaced_deployment.side_effect = ApiException(status=404)
        missing = list_services(self.db)[0]
        self.assertEqual(missing["status"], "Unknown")
        self.assertEqual(missing["detail"], "Deployment is missing from the cluster.")

    def test_scales_saved_deployment_and_reports_reconciliation(self):
        created = create_service(self.db, self.payload, "dev")
        self.apps.patch_namespaced_deployment_scale.return_value = client.V1Scale(
            spec=client.V1ScaleSpec(replicas=10),
        )
        self.assertEqual(scale_service(self.db, created["id"], 10), 10)
        self.load_client.assert_called_with(context="kind-dev", persist_config=False)
        self.apps.patch_namespaced_deployment_scale.assert_called_once_with(
            self.payload.name, created["namespace"], [{"op": "add", "path": "/spec/replicas", "value": 10}],
            _request_timeout=30,
        )
        self.apps.read_namespaced_deployment.return_value = client.V1Deployment(
            metadata=client.V1ObjectMeta(generation=2),
            spec=client.V1DeploymentSpec(
                replicas=10,
                selector=client.V1LabelSelector(match_labels={"app": self.payload.name}),
                template=client.V1PodTemplateSpec(),
            ),
            status=client.V1DeploymentStatus(
                observed_generation=1, replicas=3, updated_replicas=3, available_replicas=3,
            ),
        )
        tracked = list_services(self.db)[0]
        self.assertEqual((tracked["desired_replicas"], tracked["available_replicas"]), (10, 3))
        self.assertEqual(tracked["status"], "Pending")

    def test_scale_handles_missing_workload_and_missing_deployment(self):
        legacy = Service(name="legacy-service", runtime="fastapi")
        self.db.add(legacy)
        self.db.commit()
        self.assertIsNone(scale_service(self.db, legacy.id, 10))
        self.apps.patch_namespaced_deployment_scale.assert_not_called()

        created = create_service(self.db, self.payload, "dev")
        self.apps.patch_namespaced_deployment_scale.side_effect = ApiException(status=404)
        with self.assertRaises(DeploymentNotFoundError):
            scale_service(self.db, created["id"], 10)

    def test_reads_logs_from_saved_workload_and_keeps_other_container_output(self):
        created = create_service(self.db, self.payload, "dev")
        pod = client.V1Pod(
            metadata=client.V1ObjectMeta(name="auth-service-pod"),
            spec=client.V1PodSpec(containers=[
                client.V1Container(name="auth-service"),
                client.V1Container(name="sidecar"),
            ]),
            status=client.V1PodStatus(container_statuses=[client.V1ContainerStatus(
                name="auth-service", image=created["image"], image_id="image-id",
                ready=False, restart_count=2,
                state=client.V1ContainerState(
                    waiting=client.V1ContainerStateWaiting(reason="CrashLoopBackOff"),
                ),
            )]),
        )
        self.core.list_namespaced_pod.return_value.items.append(pod)
        self.core.read_namespaced_pod_log.side_effect = ["Startup failed\n", ApiException(status=404)]

        app, sidecar = get_service_logs(self.db, created["id"])

        self.load_client.assert_called_with(context="kind-dev", persist_config=False)
        self.core.list_namespaced_pod.assert_called_once_with(
            created["namespace"], label_selector="app=auth-service", _request_timeout=5,
        )
        self.assertEqual(app, {
            "pod": "auth-service-pod", "container": "auth-service", "previous": True,
            "logs": "Startup failed\n", "detail": None,
        })
        self.assertEqual(sidecar["logs"], "")
        self.assertIsNotNone(sidecar["detail"])
        self.core.read_namespaced_pod_log.assert_any_call(
            name="auth-service-pod", namespace=created["namespace"], container="auth-service",
            previous=True, tail_lines=200, limit_bytes=65536, _request_timeout=5,
        )
