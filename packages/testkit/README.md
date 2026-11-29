# hewnity-testkit

Test support for every lane: a fake provider that needs no ROS, a harness, and the conformance scenarios every provider must pass. Decision behind it: [HEW-ADR-0007](../../docs/decisions/0007-virtual-targets-and-simulation.md).

Status: version 0.1.0, written 2026-11-28. The fake provider passes all 21 scenarios. No ROS provider exists yet, so nothing here has been checked against a second implementation.

## What a pass means

A pass against the fake provider establishes contract behaviour only. It says nothing about ROS 2 or hardware. Every value the fake reports is labelled `simulated`.

## Using the fake provider

```python
from hewnity_testkit import FakeHarness

harness = FakeHarness()  # three joints in two assemblies, on a manual clock
provider = harness.provider  # implements hewnity_contracts.Provider
await provider.start()  # connects disarmed
await provider.arm("head")
await harness.advance(0.5)  # time moves only when you move it
```

Faults you can script: `harness.disconnect()`, `harness.reconnect()`, and `harness.stall(joint)`. A late acknowledgement is not implemented yet.

## Running the conformance scenarios against another provider

```python
import pytest
from hewnity_testkit import HarnessFactory, ProviderConformance


class TestRos2Provider(ProviderConformance):
    @pytest.fixture
    def harness_factory(self) -> HarnessFactory:
        return Ros2MockHarness  # your ProviderHarness subclass
```

Your harness supplies the provider, at least two joints in one assembly, the provider's clock, and `advance`, which for a real-time provider simply waits. Leave `supports_faults` false if you cannot inject faults; those three scenarios skip.

## The scenarios

| Area | A provider must |
|---|---|
| Startup and arming | Start disarmed and still; refuse motion while disarmed; arm per assembly; stop motion on disarm |
| Normal path | Complete a move with evidence and a legal state history; move several joints in one operation; label every observation |
| Refusals | Refuse a target outside the limits, an unknown joint, another robot's request, a capability it does not offer, and an expired request |
| Ownership | Never execute a resubmitted operation twice; refuse a second writer on a busy joint |
| Cancellation | Prevent a move cancelled before it starts; stop a move cancelled midway; ignore a cancel after completion; raise on an unknown operation |
| Faults | Report an unknown outcome when the connection is lost; resume nothing in a new session; never report a stalled joint as complete |

These cover the provider's side of the M1 acceptance list. Principal checks, permissions, and cross-surface contention belong to the supervisor in the core lane.
