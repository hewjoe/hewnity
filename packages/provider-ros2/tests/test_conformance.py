"""The shared conformance scenarios, against the ROS 2 provider on the mock target.

A pass here says the provider keeps the contract on a real ROS 2 graph with mock hardware.
It says nothing about physics, timing, or real hardware (HEW-ADR-0007).
"""

import pytest
from hewnity_testkit import HarnessFactory, ProviderConformance


class TestRos2MockProvider(ProviderConformance):
    @pytest.fixture
    def harness_factory(self, mock_harness_factory: HarnessFactory) -> HarnessFactory:
        return mock_harness_factory

    def test_a_stalled_joint_is_not_reported_complete(
        self, harness_factory: HarnessFactory
    ) -> None:
        pytest.skip(
            "the mock target cannot inject this fault: mock_components/GenericSystem has no "
            "way to hold one joint still at run time (HEW-ADR-0007, rule 3). The harness "
            "does inject the two connection faults, and `supports_faults` is all or nothing."
        )
