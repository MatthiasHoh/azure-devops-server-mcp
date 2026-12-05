import logging
from typing import Any, Dict, Optional

from azure.devops.connection import Connection

from .decorators import azure_devops_error_handler

logging.basicConfig(level=logging.INFO)

_SUITES_LOCATION_ID = "1046d5d3-ab61-4ca7-a65a-36118a978256"
_POINTS_LOCATION_ID = "52df686e-bae4-4334-b0ee-b6cf4e6f6b73"


class AzureDevOpsTestPlans:
    def __init__(self, connection: Connection):
        self.connection = connection
        self.test_plan_client = self.connection.clients.get_test_plan_client()

    @azure_devops_error_handler
    async def get_test_suites_and_points(
        self,
        project: str,
        plan_id: int,
        outcome: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return all suites and their recursively collected test points."""
        if not project:
            raise ValueError("Project name is required")
        if not plan_id or plan_id <= 0:
            raise ValueError("Valid test plan ID is required")

        suites, suite_pages = self._get_all_suites(project, plan_id)
        if not suites:
            return {
                "suites": [],
                "points": [],
                "total_suites": 0,
                "total_points": 0,
                "pagination": {
                    "suite_pages": len(suite_pages),
                    "suite_page_sizes": suite_pages,
                    "point_pages": 0,
                    "point_page_sizes_by_root": {},
                },
            }

        roots = [
            suite
            for suite in suites
            if not getattr(suite, "parent_suite", None)
            or not getattr(getattr(suite, "parent_suite", None), "id", None)
        ]
        if not roots:
            raise RuntimeError("Could not identify a root suite for complete point collection")

        all_points = []
        point_page_sizes_by_root = {}
        for root in roots:
            points, page_sizes = self._get_all_points(project, plan_id, root.id)
            all_points.extend(points)
            point_page_sizes_by_root[str(root.id)] = page_sizes

        suite_items = [
            {
                "id": suite.id,
                "name": suite.name,
                "parent_suite_id": getattr(getattr(suite, "parent_suite", None), "id", None),
            }
            for suite in suites
        ]
        point_items = []
        for point in all_points:
            results = getattr(point, "results", None)
            point_outcome = getattr(results, "outcome", None)
            point_outcome = str(point_outcome) if point_outcome is not None else None
            if outcome is not None and point_outcome != outcome:
                continue
            point_items.append(
                {
                    "id": point.id,
                    "suite_id": getattr(getattr(point, "test_suite", None), "id", None),
                    "test_case_id": getattr(
                        getattr(point, "test_case_reference", None), "id", None
                    ),
                    "outcome": point_outcome,
                }
            )

        return {
            "suites": suite_items,
            "points": point_items,
            "total_suites": len(suite_items),
            "total_points": len(point_items),
            "pagination": {
                "suite_pages": len(suite_pages),
                "suite_page_sizes": suite_pages,
                "point_pages": sum(len(sizes) for sizes in point_page_sizes_by_root.values()),
                "point_page_sizes_by_root": point_page_sizes_by_root,
            },
        }

    def _get_all_suites(self, project: str, plan_id: int):
        return self._get_all_pages(
            "[TestSuite]",
            _SUITES_LOCATION_ID,
            "7.1-preview.1",
            {"project": project, "planId": plan_id},
            {"asTreeView": "false"},
        )

    def _get_all_points(self, project: str, plan_id: int, suite_id: int):
        return self._get_all_pages(
            "[TestPoint]",
            _POINTS_LOCATION_ID,
            "7.1-preview.2",
            {"project": project, "planId": plan_id, "suiteId": suite_id},
            {
                "returnIdentityRef": "false",
                "includePointDetails": "true",
                "isRecursive": "true",
            },
        )

    def _get_all_pages(
        self,
        model_type: str,
        location_id: str,
        version: str,
        route_values: Dict[str, Any],
        base_query_parameters: Dict[str, str],
    ):
        items = []
        page_sizes = []
        token = None
        seen_tokens = set()
        while True:
            query_parameters = dict(base_query_parameters)
            if token:
                query_parameters["continuationToken"] = token
            response = self.test_plan_client._send(
                http_method="GET",
                location_id=location_id,
                version=version,
                route_values=route_values,
                query_parameters=query_parameters,
            )
            page = self.test_plan_client._deserialize(
                model_type, self.test_plan_client._unwrap_collection(response)
            )
            items.extend(page or [])
            page_sizes.append(len(page or []))
            token = response.headers.get("x-ms-continuationtoken")
            if not token:
                return items, page_sizes
            if token in seen_tokens:
                raise RuntimeError("Azure DevOps repeated a continuation token")
            seen_tokens.add(token)
