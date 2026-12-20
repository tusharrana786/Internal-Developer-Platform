from kubernetes import client
from fastapi import HTTPException

from app.services.kubernetes import WRITE_TIMEOUT

TIMEOUT = {"_request_timeout": WRITE_TIMEOUT}
GROUP = "rbac.authorization.k8s.io"
READ = ["get", "list", "watch"]


def verify_namespace(core, team):
    ns = core.read_namespace(team.namespace, **TIMEOUT)
    if (ns.metadata.uid != team.uid or ns.metadata.deletion_timestamp
            or (ns.metadata.labels or {}).get("idp.local/team") != team.name):
        raise HTTPException(409, "Team namespace ownership or state changed.")


def configure(api, team, *, initial):
    ns = team.namespace
    core = client.CoreV1Api(api)
    rbac = client.RbacAuthorizationV1Api(api)
    hard = {"pods": str(team.cpu * 4), "services": "100", "secrets": "100",
            "count/deployments.apps": "100", "count/horizontalpodautoscalers.autoscaling": "100"}
    for field in ("limits", "requests"):
        hard[f"{field}.cpu"] = str(team.cpu)
        hard[f"{field}.memory"] = f"{team.memory_gib}Gi"
    quota = {"metadata": {"name": "budget"}, "spec": {"hard": hard}}
    if initial:
        core.create_namespaced_resource_quota(ns, quota, **TIMEOUT)
        core.create_namespaced_limit_range(ns, {
            "metadata": {"name": "containers"},
            "spec": {"limits": [{"type": "Container",
                                 "defaultRequest": {"cpu": "200m", "memory": "128Mi"},
                                 "default": {"cpu": "500m", "memory": "256Mi"},
                                 "max": {"cpu": "1", "memory": "1Gi"}}]},
        }, **TIMEOUT)
        core.create_namespaced_service_account(ns, {
            "metadata": {"name": "workload"}, "automountServiceAccountToken": False,
        }, **TIMEOUT)
        local = {"podSelector": {}}
        dns = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
               "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}
        monitoring = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "idp-monitoring"}}}
        client.NetworkingV1Api(api).create_namespaced_network_policy(ns, {
            "metadata": {"name": "isolation"},
            "spec": {"podSelector": {}, "policyTypes": ["Ingress", "Egress"],
                     "ingress": [{"from": [local]}, {"from": [monitoring], "ports": [{"port": 9100}]}],
                     "egress": [{"to": [local]}, {"to": [dns], "ports": [
                         {"port": 53, "protocol": proto} for proto in ("UDP", "TCP")]}]},
        }, **TIMEOUT)
    else:
        core.patch_namespaced_resource_quota("budget", ns, quota, **TIMEOUT)

    for role in ("viewer", "developer"):
        rules = [
            {"apiGroups": [""], "resources": ["pods", "pods/log", "services", "resourcequotas", "limitranges"], "verbs": READ},
            {"apiGroups": ["apps"], "resources": ["deployments", "replicasets"], "verbs": READ},
            {"apiGroups": ["autoscaling"], "resources": ["horizontalpodautoscalers"], "verbs": READ},
        ]
        if role == "developer":
            rules.append({"apiGroups": [""], "resources": ["pods/portforward"], "verbs": ["create", "get"]})
            rules.append({"apiGroups": ["apps"], "resources": ["deployments/scale"],
                          "verbs": ["get", "patch", "update"]})
        if initial:
            rbac.create_namespaced_role(ns, {"metadata": {"name": role}, "rules": rules}, **TIMEOUT)
        binding = {"metadata": {"name": role},
                   "roleRef": {"apiGroup": GROUP, "kind": "Role", "name": role},
                   "subjects": [{"apiGroup": GROUP, "kind": "User", "name": user}
                                for user, assigned in team.members.items() if assigned == role]}
        if initial:
            rbac.create_namespaced_role_binding(ns, binding, **TIMEOUT)
        else:
            rbac.patch_namespaced_role_binding(role, ns, binding, _content_type="application/merge-patch+json", **TIMEOUT)


def remove_namespace(core, team):
    core.delete_namespace(team.namespace, body=client.V1DeleteOptions(
        preconditions=client.V1Preconditions(uid=team.uid)), **TIMEOUT)


def check_empty(api, ns):
    core = client.CoreV1Api(api)
    apps = client.AppsV1Api(api)
    batch = client.BatchV1Api(api)
    for listing in (core.list_namespaced_pod, core.list_namespaced_secret, core.list_namespaced_service,
                    core.list_namespaced_persistent_volume_claim, apps.list_namespaced_deployment,
                    apps.list_namespaced_stateful_set, apps.list_namespaced_daemon_set,
                    apps.list_namespaced_replica_set, batch.list_namespaced_job, batch.list_namespaced_cron_job,
                    client.NetworkingV1Api(api).list_namespaced_ingress,
                    client.AutoscalingV2Api(api).list_namespaced_horizontal_pod_autoscaler):
        if listing(ns, limit=1, **TIMEOUT).items:
            raise HTTPException(409, "Remove workloads, Secrets and storage first.")
    if any(cm.metadata.name != "kube-root-ca.crt" for cm in core.list_namespaced_config_map(ns, **TIMEOUT).items):
        raise HTTPException(409, "Remove team ConfigMaps first.")
