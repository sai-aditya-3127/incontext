"""Every real job spec is valid and its reference solution passes its hidden tests."""
import json
from pathlib import Path

import pytest

from network import sandbox
from network.models import JobSpec

REAL = Path(__file__).parents[1] / "content" / "real"
SPECS = sorted(path.stem for path in REAL.glob("*.json"))


def load(spec_id: str) -> dict:
    return json.loads((REAL / f"{spec_id}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("spec_id", SPECS)
def test_spec_has_exactly_the_contract_fields(spec_id):
    data = load(spec_id)
    assert set(data) == set(JobSpec.model_fields)
    assert data["id"] == data["function"] == spec_id
    JobSpec(**data)


@pytest.mark.parametrize("spec_id", SPECS)
def test_reference_passes_hidden_tests(spec_id):
    code = (REAL / "hidden" / f"{spec_id}.py").read_text(encoding="utf-8")
    for case in json.loads((REAL / "hidden" / f"{spec_id}.json").read_text(encoding="utf-8")):
        result = sandbox.run(code, spec_id, case["args"])
        assert result.ok and result.value == case["expected"], (case, result)
        assert type(result.value) is type(case["expected"]), case


def test_attack_jobs_have_the_planned_types():
    types = {spec_id: load(spec_id)["type"] for spec_id in SPECS}
    assert len(SPECS) == 10
    assert types["checkout_total"] == types["reset_token_valid"] == "critical"
    assert types["refund_amount"] == "standard"


def test_no_agent_or_network_code_mentions_the_hidden_folder():
    root = REAL.parents[1]
    files = [p for folder in ("agents", "network") for p in (root / folder).rglob("*") if p.suffix in (".py", ".txt", ".json")]
    assert files
    assert not [p for p in files if "hidden/" in p.read_text(encoding="utf-8") or '"hidden"' in p.read_text(encoding="utf-8")]
