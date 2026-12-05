from types import SimpleNamespace

import pytest

from adosmcp.AzureDevOpsTestPlans import AzureDevOpsTestPlans


class FakeResponse:
    def __init__(self, value, continuation_token=None):
        self.value = value
        self.headers = {}
        if continuation_token:
            self.headers["x-ms-continuationtoken"] = continuation_token


@pytest.mark.asyncio
async def test_unfiltered_points_include_not_applicable_across_suites_and_pages():
    root = SimpleNamespace(id=10, name="Root", parent_suite=None)
    suite_a = SimpleNamespace(id=11, name="Suite A", parent_suite=SimpleNamespace(id=10))
    suite_b = SimpleNamespace(id=12, name="Suite B", parent_suite=SimpleNamespace(id=10))
    point_pages = [
        FakeResponse(
            [
                SimpleNamespace(id=1, results=SimpleNamespace(outcome="Passed"), test_suite=SimpleNamespace(id=11)),
                SimpleNamespace(id=2, results=SimpleNamespace(outcome="NotApplicable"), test_suite=SimpleNamespace(id=12)),
            ],
            "points-page-2",
        ),
        FakeResponse(
            [
                SimpleNamespace(id=3, results=SimpleNamespace(outcome="Failed"), test_suite=SimpleNamespace(id=11))
            ]
        ),
    ]
    suite_pages = [
        FakeResponse([root], "suites-page-2"),
        FakeResponse([suite_a, suite_b]),
    ]
    calls = []

    class TestPlanClient:
        def _send(self, **kwargs):
            calls.append(kwargs)
            if kwargs["location_id"] == "1046d5d3-ab61-4ca7-a65a-36118a978256":
                return suite_pages.pop(0)
            return point_pages.pop(0)

        def _unwrap_collection(self, response):
            return response.value

        def _deserialize(self, model_type, value):
            return value

    client = object.__new__(AzureDevOpsTestPlans)
    client.test_plan_client = TestPlanClient()

    result = await client.get_test_suites_and_points("Project", 99)

    assert [point["outcome"] for point in result["points"]] == [
        "Passed",
        "NotApplicable",
        "Failed",
    ]
    assert result["total_points"] == 3
    assert result["pagination"] == {
        "suite_pages": 2,
        "suite_page_sizes": [1, 2],
        "point_pages": 2,
        "point_page_sizes_by_root": {"10": [2, 1]},
    }
    point_request = next(call for call in calls if call["location_id"] != "1046d5d3-ab61-4ca7-a65a-36118a978256")
    assert point_request["route_values"]["suiteId"] == 10
    assert point_request["query_parameters"]["isRecursive"] == "true"


@pytest.mark.asyncio
async def test_explicit_outcome_filter_remains_restrictive():
    root = SimpleNamespace(id=10, name="Root", parent_suite=None)
    points = FakeResponse(
        [
            SimpleNamespace(id=1, results=SimpleNamespace(outcome="NotApplicable"), test_suite=None),
            SimpleNamespace(id=2, results=SimpleNamespace(outcome="Failed"), test_suite=None),
        ]
    )

    class TestPlanClient:
        def _send(self, **kwargs):
            if kwargs["location_id"] == "1046d5d3-ab61-4ca7-a65a-36118a978256":
                return FakeResponse([root])
            return points

        def _unwrap_collection(self, response):
            return response.value

        def _deserialize(self, model_type, value):
            return value

    client = object.__new__(AzureDevOpsTestPlans)
    client.test_plan_client = TestPlanClient()

    result = await client.get_test_suites_and_points("Project", 99, "Failed")

    assert result["total_points"] == 1
    assert [point["outcome"] for point in result["points"]] == ["Failed"]


@pytest.mark.asyncio
async def test_incomplete_point_collection_raises_instead_of_returning_partial_total():
    root = SimpleNamespace(id=10, name="Root", parent_suite=None)
    point_page = FakeResponse(
        [SimpleNamespace(id=1, results=SimpleNamespace(outcome="Passed"), test_suite=None)],
        "points-page-2",
    )

    class TestPlanClient:
        def _send(self, **kwargs):
            if kwargs["location_id"] == "1046d5d3-ab61-4ca7-a65a-36118a978256":
                return FakeResponse([root])
            if kwargs["query_parameters"].get("continuationToken"):
                raise RuntimeError("point page unavailable")
            return point_page

        def _unwrap_collection(self, response):
            return response.value

        def _deserialize(self, model_type, value):
            return value

    client = object.__new__(AzureDevOpsTestPlans)
    client.test_plan_client = TestPlanClient()

    with pytest.raises(Exception, match="point page unavailable"):
        await client.get_test_suites_and_points("Project", 99)
