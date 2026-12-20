"""Run once as a cluster administrator before enabling tenant provisioning."""
from contextlib import ExitStack
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4

from kubernetes import client, config
from kubernetes.stream import stream

from app.core.config import settings
from app.services.tenants import TIMEOUT, configure, remove_namespace


def start(core, namespace, name):
    core.create_namespaced_pod(namespace, {
        "metadata": {"name": name},
        "spec": {"automountServiceAccountToken": False, "restartPolicy": "Never",
                 "securityContext": {"runAsNonRoot": True, "runAsUser": 10001,
                                     "seccompProfile": {"type": "RuntimeDefault"}},
                 "containers": [{"name": "probe", "image": "busybox:1.37",
                                 "securityContext": {"allowPrivilegeEscalation": False,
                                                     "capabilities": {"drop": ["ALL"]}},
                                 "command": ["sh", "-c", "cd /tmp && echo ready >index.html && exec httpd -f -p 8080"]}]},
    }, **TIMEOUT)


def address(core, namespace, name):
    deadline = monotonic() + 120
    while monotonic() < deadline:
        status = core.read_namespaced_pod(name, namespace, **TIMEOUT).status
        if status.phase == "Running" and status.pod_ip:
            return status.pod_ip
        sleep(1)
    raise RuntimeError(f"Probe {namespace}/{name} did not start")


def check(core, namespace, target, allowed):
    result = stream(core.connect_get_namespaced_pod_exec, "source", namespace,
                    command=["sh", "-c", f"wget -T 2 -qO- http://{target}:8080/ || echo blocked"],
                    stderr=True, stdout=True, stdin=False, tty=False, _request_timeout=15)
    expected = "ready" if allowed else "blocked"
    if result.strip().splitlines()[-1:] != [expected]:
        raise RuntimeError(f"{namespace} to {target} expected {expected}, received {result!r}")


def main():
    context = "kind-" + settings.kind_cluster_name
    with config.new_client_from_config(context=context, persist_config=False) as api, ExitStack() as cleanup:
        core = client.CoreV1Api(api)
        names = ["idp-probe-" + uuid4().hex[:12] for _ in range(2)]
        for ns in names:
            created = core.create_namespace({"metadata": {"name": ns}}, **TIMEOUT)
            team = SimpleNamespace(namespace=ns, uid=created.metadata.uid, cpu=1, memory_gib=1, members={})
            cleanup.callback(remove_namespace, core, team)
            for pod in ("source", "target"):
                start(core, ns, pod)
        inside, outside = names
        for ns in names:
            address(core, ns, "source")
        a, b = [address(core, ns, "target") for ns in names]
        check(core, inside, b, True)
        check(core, outside, a, True)
        # Apply the production policy to only one side to exercise each direction independently.
        configure(api, SimpleNamespace(namespace=inside, cpu=1, memory_gib=1, members={}), initial=True)
        sleep(5)
        for _ in range(2):
            check(core, inside, a, True)
            check(core, outside, b, True)
            check(core, inside, b, False)
            check(core, outside, a, False)
    print(f"{context} passed same-namespace, ingress and egress checks.")


if __name__ == "__main__":
    main()
