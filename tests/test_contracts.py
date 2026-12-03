import pytest
from pydantic import ValidationError

from workflow_agent.contracts import Intent, Plan, compile_plan
from workflow_agent.models import local_endpoint


def plan_data():
    return compile_plan(Intent(workflow="requests", record_ids=["REQ-1041"], reason="test"), {"REQ-1041"}).model_dump()


@pytest.mark.parametrize("mutation", ["cycle", "missing", "duplicate", "cross-record", "unknown-tool"])
def test_reject_invalid_graph(mutation):
    data = plan_data()
    if mutation == "cycle":
        data["nodes"][0]["dependencies"] = [data["nodes"][-1]["id"]]
    elif mutation == "missing":
        data["nodes"][1]["dependencies"] = ["missing"]
    elif mutation == "duplicate":
        data["nodes"][1]["id"] = data["nodes"][0]["id"]
    elif mutation == "cross-record":
        data["nodes"][1]["record_id"] = "unrelated"
    else:
        data["nodes"][1]["tool"] = "shell"
    with pytest.raises(ValidationError):
        Plan.model_validate(data)


def test_planner_cannot_select_other_records():
    with pytest.raises(ValueError, match="unavailable"):
        compile_plan(Intent(workflow="requests", record_ids=["REQ-9999"], reason="test"), {"REQ-1041"})


@pytest.mark.parametrize("url", ["https://example.com", "http://localhost:8765", "http://127.0.0.1.evil.com", "http://user:pass@127.0.0.1", "http://127.0.0.1/path"])
def test_local_only_endpoint(url):
    with pytest.raises(ValueError):
        local_endpoint(url)
