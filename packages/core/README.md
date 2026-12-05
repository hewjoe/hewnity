# hewnity-core

The supervisor: the one set of handlers every surface will call to operate a robot. It is a plain Python library with no network, no command line, and no ROS, and it depends only on `hewnity-contracts`. Decisions behind it: [HEW-ADR-0003](../../docs/decisions/0003-runtime-shape-and-integration-mechanism.md) and [HEW-ADR-0006](../../docs/decisions/0006-operator-and-agent-interfaces.md).

Status: being built. So far it holds the operation record and the two stores that keep it.
