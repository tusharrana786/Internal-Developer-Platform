import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import Depends, FastAPI
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.controllers import teams, environmentController, serviceController
from app.core.config import settings
from app.db.database import Base
from app.db.dependencies import get_db
from app.models.service import Service, ServiceWorkload
from app.services.kubernetes import secret_name


class Teams(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        self.app = FastAPI()
        self.app.include_router(teams.router)
        for router in (serviceController.router, environmentController.router):
            self.app.include_router(router, dependencies=[Depends(teams.authorize)])
        self.app.dependency_overrides[get_db] = lambda: self.db
        self.enterContext(patch.multiple(settings, idp_admins=["root"], idp_network_policy_verified=True,
                                        idp_users={k: SecretStr(k * 32) for k in ("root", "dev", "read")}))
        self.enterContext(patch("kubernetes.config.new_client_from_config"))
        for api in ("CoreV1Api", "RbacAuthorizationV1Api", "NetworkingV1Api", "AppsV1Api",
                    "BatchV1Api", "AutoscalingV2Api"):
            setattr(self, api, self.enterContext(patch("kubernetes.client." + api)).return_value)
        self.core = self.CoreV1Api
        def namespace(name, **kwargs):
            return SimpleNamespace(metadata=SimpleNamespace(name=name, uid=name + "-uid",
                labels={"idp.local/team": name.removeprefix("idp-team-")}, deletion_timestamp=None))
        self.core.create_namespace.side_effect = lambda body, **kw: namespace(body["metadata"]["name"])
        self.core.read_namespace.side_effect = namespace
        self.spec = dict(name="pay", cpu=4, memory_gib=8, members={"dev": "developer", "read": "viewer"})
        self.assertEqual(self.call("POST", "/teams", self.spec, "root"), 201)

    def call(self, method, path, body=None, user="dev", team="pay", query=b""):
        messages = []

        async def receive():
            return {"type": "http.request", "body": json.dumps(body).encode() if body else b""}

        async def send(message):
            messages.append(message)

        headers = [(b"authorization", ("Bearer " + user * 32).encode()), (b"x-team", team.encode()),
                   (b"content-type", b"application/json")]
        asyncio.run(self.app({"type": "http", "method": method, "path": path, "query_string": query,
                              "headers": headers, "scheme": "http", "http_version": "1.1"}, receive, send))
        self.body = json.loads(b"".join(m.get("body", b"") for m in messages))
        return messages[0]["status"]

    def test_provision(self):
        quota = self.core.create_namespaced_resource_quota.call_args.args[1]["spec"]["hard"]
        self.assertEqual((quota["limits.cpu"], quota["limits.memory"]), ("4", "8Gi"))
        self.assertEqual(self.RbacAuthorizationV1Api.create_namespaced_role_binding.call_count, 2)
        self.NetworkingV1Api.create_namespaced_network_policy.assert_called_once()
        self.core.create_namespaced_limit_range.assert_called_once()
        self.assertNotEqual(secret_name("idp-team-pay", "one"), secret_name("idp-team-pay", "two"))

    def test_platform_admin_access_without_membership(self):
        self.assertEqual(self.call("GET", "/teams", user="root"), 200)
        self.assertEqual(self.body["users"], ["dev", "read"])
        self.assertEqual(self.body["teams"][0]["role"], "admin")
        self.assertEqual(self.call("GET", "/services", user="root"), 200)

    def test_invalid_members_rejected_before_provisioning(self):
        for members in ({}, {"root": "developer"}, {"dev": "developer", "root": "viewer"}):
            with self.subTest(members=members):
                spec = dict(self.spec, members=members)
                self.assertEqual(self.call("POST", "/teams", dict(spec, name="new"), "root"), 422)
                self.assertEqual(self.call("PUT", "/teams/pay", spec, "root"), 422)
        self.core.create_namespace.assert_called_once()
        self.RbacAuthorizationV1Api.patch_namespaced_role_binding.assert_not_called()

    def test_access(self):
        self.assertEqual(self.call("GET", "/teams", user="bad"), 401)
        self.assertEqual(self.call("POST", "/teams", self.spec), 403)
        self.assertEqual(self.call("POST", "/services", user="read"), 403)
        self.assertEqual(self.call("GET", "/services", team="_legacy"), 404)
        self.assertEqual(self.call("POST", "/teams", dict(self.spec, name="other", members={"read": "developer"}), "root"), 201)
        self.assertEqual(self.call("GET", "/services", team="other"), 403)
        self.db.add(Service(id=8, name="private", runtime="fastapi", workload=ServiceWorkload(
            context=teams.context(), namespace="idp-team-other", image="private")))
        self.db.commit()
        self.assertEqual(self.call("GET", "/services"), 200)
        self.assertEqual(self.body, [])
        for endpoint in ("logs", "environment-variables", "autoscaling"):
            self.assertEqual(self.call("GET", "/services/8/" + endpoint), 404)
        self.assertEqual(self.call("PATCH", "/services/8/scale", {"replicas": 2}), 404)
        self.core.read_namespaced_secret.assert_not_called()
        self.assertEqual(self.call("DELETE", "/teams/other", user="root", query=b"confirm=other"), 409)
        self.core.delete_namespace.assert_not_called()

    def test_revoke(self):
        self.assertEqual(self.call("PUT", "/teams/pay", dict(self.spec, members={"read": "viewer"}), "root"), 200)
        self.assertEqual(self.call("GET", "/services"), 403)
        self.assertEqual(self.RbacAuthorizationV1Api.patch_namespaced_role_binding.call_count, 2)
        self.assertEqual(self.call("GET", "/services", user="read"), 200)

    def test_delete_checks_identity_and_uses_uid_precondition(self):
        self.assertEqual(self.call("DELETE", "/teams/pay", user="root", query=b"confirm=wrong"), 409)
        for api in (self.core, self.AppsV1Api, self.BatchV1Api, self.NetworkingV1Api, self.AutoscalingV2Api):
            for resource in ("pod", "secret", "service", "persistent_volume_claim", "deployment",
                             "stateful_set", "daemon_set", "replica_set", "job", "cron_job", "ingress",
                             "horizontal_pod_autoscaler", "config_map"):
                getattr(api, "list_namespaced_" + resource).return_value.items = []
        self.core.list_namespaced_secret.return_value.items = ["important"]
        self.assertEqual(self.call("DELETE", "/teams/pay", user="root", query=b"confirm=pay"), 409)
        self.core.delete_namespace.assert_not_called()
        self.core.list_namespaced_secret.return_value.items = []
        self.assertEqual(self.call("DELETE", "/teams/pay", user="root", query=b"confirm=pay"), 200)
        self.assertEqual(self.core.delete_namespace.call_args.kwargs["body"].preconditions.uid, "idp-team-pay-uid")
