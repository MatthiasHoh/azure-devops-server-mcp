from types import SimpleNamespace

import pytest

from adosmcp.AzureDevOpsWorkItems import AzureDevOpsWorkItems


def work_item(work_item_id, fields):
    return SimpleNamespace(
        id=work_item_id,
        fields=fields,
        url=f"https://ado.test/workitems/{work_item_id}",
        rev=3,
    )


@pytest.mark.asyncio
async def test_list_work_items_projects_requested_fields_for_flat_wiql():
    calls = []

    class WorkItemTrackingClient:
        def query_by_wiql(self, wiql):
            return SimpleNamespace(work_items=[SimpleNamespace(id=7)])

        def get_work_items(self, **kwargs):
            calls.append(kwargs)
            return [
                work_item(
                    7,
                    {
                        "System.Title": "Example",
                        "System.State": "Active",
                        "System.WorkItemType": "Bug",
                        "System.AssignedTo": {
                            "displayName": "Ada",
                            "uniqueName": "ada@example.test",
                            "id": "identity-7",
                            "url": "private-url",
                        },
                        "Custom.Score": 5,
                    },
                )
            ]

    client = object.__new__(AzureDevOpsWorkItems)
    client.wit_client = WorkItemTrackingClient()

    result = await client.list_work_items(
        "Project",
        "SELECT [System.Id] FROM WorkItems WHERE [System.Id] = 7",
        fields=["Custom.Score", "System.AssignedTo"],
    )

    assert result[0]["id"] == 7
    assert result[0]["fields"] == {
        "Custom.Score": 5,
        "System.AssignedTo": {
            "display_name": "Ada",
            "unique_name": "ada@example.test",
            "id": "identity-7",
        },
    }
    assert calls == [
        {
            "ids": [7],
            "project": "Project",
            "fields": ["Custom.Score", "System.AssignedTo"],
            "expand": "Fields",
        }
    ]


@pytest.mark.asyncio
async def test_list_work_items_keeps_default_summary_without_field_projection():
    class WorkItemTrackingClient:
        def query_by_wiql(self, wiql):
            return SimpleNamespace(work_items=[SimpleNamespace(id=7)])

        def get_work_items(self, **kwargs):
            assert kwargs == {
                "ids": [7],
                "project": "Project",
                "expand": "Fields",
            }
            return [
                work_item(
                    7,
                    {
                        "System.Title": "Example",
                        "System.State": "Active",
                        "System.WorkItemType": "Bug",
                        "System.AssignedTo": "Ada",
                    },
                )
            ]

    client = object.__new__(AzureDevOpsWorkItems)
    client.wit_client = WorkItemTrackingClient()

    result = await client.list_work_items("Project")

    assert result == [
        {
            "id": 7,
            "title": "Example",
            "state": "Active",
            "work_item_type": "Bug",
            "assigned_to": "Ada",
            "url": "https://ado.test/workitems/7",
            "rev": 3,
        }
    ]


@pytest.mark.asyncio
async def test_list_work_items_preserves_wiql_result_order():
    class WorkItemTrackingClient:
        def query_by_wiql(self, wiql):
            return SimpleNamespace(
                work_items=[SimpleNamespace(id=8), SimpleNamespace(id=7)]
            )

        def get_work_items(self, **kwargs):
            return [
                work_item(7, {"System.Title": "Seven"}),
                work_item(8, {"System.Title": "Eight"}),
            ]

    client = object.__new__(AzureDevOpsWorkItems)
    client.wit_client = WorkItemTrackingClient()

    result = await client.list_work_items("Project", "SELECT [System.Id] FROM WorkItems")

    assert [item["id"] for item in result] == [8, 7]


@pytest.mark.asyncio
async def test_explicit_id_batch_reports_missing_work_items():
    calls = []

    class WorkItemTrackingClient:
        def get_work_items(self, **kwargs):
            calls.append(kwargs)
            return [work_item(7, {"System.Title": "Available"})]

    client = object.__new__(AzureDevOpsWorkItems)
    client.wit_client = WorkItemTrackingClient()

    result = await client.get_work_items_by_ids([7, 404])

    assert result["complete"] is False
    assert result["missing_ids"] == [404]
    assert [item["id"] for item in result["items"]] == [7]
    assert calls == [
        {
            "ids": [7, 404],
            "error_policy": "Omit",
            "expand": "Fields",
        }
    ]


@pytest.mark.asyncio
async def test_list_work_items_does_not_return_partial_success_after_batch_failure():
    ids = [SimpleNamespace(id=item_id) for item_id in range(1, 22)]
    calls = 0

    class WorkItemTrackingClient:
        def query_by_wiql(self, wiql):
            return SimpleNamespace(work_items=ids)

        def get_work_items(self, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("second batch failed")
            return [work_item(item_id, {}) for item_id in kwargs["ids"]]

    client = object.__new__(AzureDevOpsWorkItems)
    client.wit_client = WorkItemTrackingClient()

    with pytest.raises(Exception, match="second batch failed"):
        await client.list_work_items("Project")
