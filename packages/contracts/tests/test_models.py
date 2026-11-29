import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from hewnity_contracts import (
    CAPABILITIES,
    CATALOG,
    ArmState,
    AssemblyStatus,
    Cadence,
    MetricSpec,
    Observation,
    PrivacyClass,
    Profile,
    ProviderInfo,
    ProviderStatus,
    SafetyClass,
    Target,
    Tier,
    Unit,
    ValueKind,
    assembly_of,
    deg_to_rad,
    lookup,
    rad_to_deg,
)
from hewnity_contracts.export import differences, render
from pydantic import ValidationError

NOW = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
PACKAGE = Path(__file__).resolve().parents[1]


def observation(**overrides: Any) -> Observation:
    data: dict[str, Any] = {
        "name": "head.rothead.position",
        "value": 0.2,
        "unit": Unit.RADIAN,
        "kind": ValueKind.SIMULATED,
        "observed_at": NOW,
        "source": "fake",
    }
    data.update(overrides)
    return Observation.model_validate(data)


def load(name: str) -> Any:
    return yaml.safe_load((PACKAGE / "tests" / "fixtures" / name).read_text())


# Observations


def test_an_unknown_value_has_no_number() -> None:
    assert observation(value=None, kind=ValueKind.UNKNOWN).value is None


def test_a_number_cannot_be_labelled_unknown() -> None:
    with pytest.raises(ValidationError, match="unknown"):
        observation(kind=ValueKind.UNKNOWN)


def test_a_missing_number_cannot_be_labelled_measured() -> None:
    with pytest.raises(ValidationError, match="unknown"):
        observation(value=None, kind=ValueKind.MEASURED)


def test_staleness_depends_on_when_it_was_observed() -> None:
    reading = observation()

    assert not reading.is_stale(NOW + timedelta(seconds=1), max_age=timedelta(seconds=2))
    assert reading.is_stale(NOW + timedelta(seconds=3), max_age=timedelta(seconds=2))


def test_degrees_and_radians_convert_both_ways() -> None:
    assert math.isclose(rad_to_deg(deg_to_rad(20.0)), 20.0)


def test_a_joint_belongs_to_its_assembly() -> None:
    assert assembly_of("head.rothead") == "head"


# Providers


def provider_info(**overrides: Any) -> ProviderInfo:
    data: dict[str, Any] = {
        "id": "fake",
        "version": "0.1.0",
        "target": Target.FAKE,
        "robot_id": "inmoov-joe",
        "capabilities": ("joint.move",),
        "position_evidence": ValueKind.SIMULATED,
    }
    data.update(overrides)
    return ProviderInfo.model_validate(data)


@pytest.mark.parametrize("target", [Target.FAKE, Target.MOCK, Target.SIM, Target.REPLAY])
def test_a_virtual_target_cannot_claim_a_measurement(target: Target) -> None:
    with pytest.raises(ValidationError, match="simulated"):
        provider_info(target=target, position_evidence=ValueKind.MEASURED)


@pytest.mark.parametrize("evidence", [ValueKind.MEASURED, ValueKind.COMMANDED])
def test_hardware_may_offer_measured_or_commanded_evidence(evidence: ValueKind) -> None:
    assert (
        provider_info(target=Target.HARDWARE, position_evidence=evidence).target is Target.HARDWARE
    )


def test_a_session_exists_exactly_while_connected() -> None:
    head = AssemblyStatus(name="head", arm_state=ArmState.DISARMED, joints=("head.neck",))

    assert ProviderStatus(connected=True, session_id="s1", assemblies=(head,)).connected
    with pytest.raises(ValidationError, match="session_id"):
        ProviderStatus(connected=True, session_id=None, assemblies=(head,))
    with pytest.raises(ValidationError, match="session_id"):
        ProviderStatus(connected=False, session_id="s1", assemblies=(head,))


# Capabilities


def test_every_capability_publishes_an_argument_schema() -> None:
    for spec in CAPABILITIES.values():
        schema = spec.args_json_schema()
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False


def test_no_capability_is_free_by_default() -> None:
    assert all(spec.default_safety_class is not SafetyClass.FREE for spec in CAPABILITIES.values())


# Profiles


def test_the_sketched_head_profile_is_valid() -> None:
    profile = Profile.model_validate(load("head.yaml"))

    assert profile.robot.id == "inmoov-joe"
    assert set(profile.targets) == {Target.FAKE, Target.MOCK, Target.SIM, Target.HARDWARE}
    assert profile.wiring.joints["head.rollNeck"].controller == "mega-right"
    assert profile.services.recorder.media is False
    assert profile.services.recorder.telemetry.ring == "10m"
    assert profile.services.agent.enabled is False


def test_the_sketched_rover_profile_is_valid() -> None:
    profile = Profile.model_validate(load("rover.yaml"))

    assert profile.capabilities["navigation.go_to"] == "ros2.nav2"
    assert profile.wiring.joints == {}
    assert profile.services.api.bind == "127.0.0.1:8640"


def test_a_joint_cannot_name_a_missing_controller() -> None:
    data = load("head.yaml")
    data["wiring"]["joints"]["head.neck"]["controller"] = "mega-centre"

    with pytest.raises(ValidationError, match="unknown controller 'mega-centre'"):
        Profile.model_validate(data)


def test_a_joint_cannot_name_a_missing_power_domain() -> None:
    data = load("head.yaml")
    data["wiring"]["joints"]["head.neck"]["power"] = "torso-rail"

    with pytest.raises(ValidationError, match="unknown power domain 'torso-rail'"):
        Profile.model_validate(data)


def test_a_profile_needs_the_schema_marker() -> None:
    data = load("rover.yaml")
    data["schema"] = "hewnity.profile/v9"

    with pytest.raises(ValidationError):
        Profile.model_validate(data)


def test_a_profile_refuses_unknown_targets_and_keys() -> None:
    unknown_target = load("rover.yaml")
    unknown_target["targets"]["cloud"] = {}
    unknown_key = load("rover.yaml")
    unknown_key["limits_override"] = True

    with pytest.raises(ValidationError):
        Profile.model_validate(unknown_target)
    with pytest.raises(ValidationError):
        Profile.model_validate(unknown_key)


# Metric catalog


def test_metric_names_are_unique() -> None:
    names = [metric.name for metric in CATALOG]

    assert len(names) == len(set(names))


def test_a_listed_metric_can_be_looked_up() -> None:
    assert lookup("joint.position.commanded").unit is Unit.RADIAN


def test_an_unlisted_metric_is_an_error() -> None:
    with pytest.raises(KeyError):
        lookup("joint.position.secret")


def metric(**overrides: Any) -> MetricSpec:
    data: dict[str, Any] = {
        "name": "camera.frame.count",
        "description": "Frames captured.",
        "unit": Unit.COUNT,
        "source": "provider",
        "cadence": Cadence.EVENT,
        "tier": Tier.MEDIA,
        "privacy": PrivacyClass.PERSONAL,
    }
    data.update(overrides)
    return MetricSpec.model_validate(data)


def test_media_is_always_personal() -> None:
    assert metric().privacy is PrivacyClass.PERSONAL
    with pytest.raises(ValidationError, match="personal"):
        metric(privacy=PrivacyClass.NONE)


def test_a_period_goes_with_periodic_cadence_only() -> None:
    with pytest.raises(ValidationError, match="period_s"):
        metric(cadence=Cadence.PERIODIC)
    with pytest.raises(ValidationError, match="period_s"):
        metric(period_s=1.0)


# Published schemas


def test_published_schemas_match_the_code() -> None:
    assert differences(PACKAGE / "schemas") == []


def test_rendering_is_deterministic() -> None:
    assert render() == render()
