import pytest
from hewnity_testkit import FakeHarness, HarnessFactory, ProviderConformance


class TestFakeProvider(ProviderConformance):
    @pytest.fixture
    def harness_factory(self) -> HarnessFactory:
        return FakeHarness
