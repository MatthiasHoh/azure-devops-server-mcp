from types import SimpleNamespace

import pytest
from azure.devops.exceptions import AzureDevOpsServiceError

from adosmcp.AzureDevOpsWorkItems import AzureDevOpsWorkItems


@pytest.mark.asyncio
async def test_work_item_comments_preserve_default_list_and_order():
    response = SimpleNamespace(
        comments=[
            SimpleNamespace(
                id=7,
                text="latest",
                created_date=None,
                format="markdown",
                rendered_text="<p>latest</p>",
                mentions=[],
            )
        ],
        continuation_token=None,
        total_count=1,
        count=1,
    )
    calls = []

    class WorkItemTrackingClient:
        def get_comments(self, **kwargs):
            calls.append(kwargs)
            return response

    client = object.__new__(AzureDevOpsWorkItems)
    client.wit_client = WorkItemTrackingClient()

    result = await client.get_work_item_comments("Project", 42)

    assert result == [{"id": 7, "text": "latest"}]
    assert calls == [{"project": "Project", "work_item_id": 42, "top": 50}]


@pytest.mark.asyncio
async def test_work_item_comments_opt_in_page_sanitizes_rendered_fields():
    response = SimpleNamespace(
        comments=[
            SimpleNamespace(
                id=8,
                text="hello",
                created_date=None,
                format="html",
                rendered_text='<p onclick="run()">Hello <b>there</b><a href="https://example.test">link</a><script></iframe>bad()</script></p>',
                mentions=[
                    SimpleNamespace(
                        artifact_type="user",
                        target_id="private-id",
                        url="private-url",
                    ),
                    SimpleNamespace(
                        artifact_type="user",
                        target_id="another-id",
                        url="another-url",
                    ),
                ],
            )
        ],
        continuation_token="opaque-api-cursor",
        total_count=3,
        count=1,
    )
    calls = []

    class WorkItemTrackingClient:
        def get_comments(self, **kwargs):
            calls.append(kwargs)
            return response

    client = object.__new__(AzureDevOpsWorkItems)
    client.wit_client = WorkItemTrackingClient()

    result = await client.get_work_item_comments(
        "Project", 42, page_size=1, order="asc", include_rendered=True
    )

    assert result["comments"] == [
        {
            "id": 8,
            "text": "hello",
            "format": "html",
            "rendered_html": '<p>Hello <b>there</b>link</p>',
            "mentions": [{"type": "user", "count": 2}],
        }
    ]
    assert result["has_more"] is True
    assert result["continuation_token"]
    assert "opaque-api-cursor" not in result["continuation_token"]
    assert calls == [
        {
            "project": "Project",
            "work_item_id": 42,
            "top": 1,
            "order": "asc",
            "expand": "all",
        }
    ]


@pytest.mark.asyncio
async def test_work_item_comments_continuation_returns_explicit_completion():
    responses = iter(
        [
            SimpleNamespace(comments=[], continuation_token="api-page-2"),
            SimpleNamespace(comments=[], continuation_token=None),
        ]
    )
    calls = []

    class WorkItemTrackingClient:
        def get_comments(self, **kwargs):
            calls.append(kwargs)
            return next(responses)

    client = object.__new__(AzureDevOpsWorkItems)
    client.wit_client = WorkItemTrackingClient()

    first_page = await client.get_work_item_comments("Project", 42, page_size=20)
    last_page = await client.get_work_item_comments(
        "Project",
        42,
        page_size=20,
        continuation_token=first_page["continuation_token"],
    )

    assert first_page["has_more"] is True
    assert last_page == {
        "comments": [],
        "continuation_token": None,
        "has_more": False,
    }
    assert calls[1]["continuation_token"] == "api-page-2"


@pytest.mark.asyncio
async def test_work_item_comments_error_does_not_expose_exception_details():
    class ServiceError(AzureDevOpsServiceError):
        def __init__(self):
            self.status_code = 403
            self.code = 0

        def __str__(self):
            return "sensitive server response"

    class WorkItemTrackingClient:
        def get_comments(self, **kwargs):
            raise ServiceError()

    client = object.__new__(AzureDevOpsWorkItems)
    client.wit_client = WorkItemTrackingClient()

    with pytest.raises(Exception) as error:
        await client.get_work_item_comments("Project", 42)

    assert "HTTP 403" in str(error.value)
    assert "error code 0" not in str(error.value)
    assert "sensitive server response" not in str(error.value)
