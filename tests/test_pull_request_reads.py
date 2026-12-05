from types import SimpleNamespace

import pytest

from adosmcp.AzureDevOpsPullRequests import AzureDevOpsPullRequests


class FakeResponse:
    def __init__(self, value, continuation_token=None):
        self.value = value
        self.headers = {}
        if continuation_token:
            self.headers["x-ms-continuationtoken"] = continuation_token


def commit(commit_id):
    return SimpleNamespace(
        commit_id=commit_id,
        author=None,
        committer=None,
        comment=f"commit {commit_id}",
        url=None,
        remote_url=None,
    )


@pytest.mark.asyncio
async def test_pull_request_commits_continue_in_order_and_keep_item_shape():
    pages = [FakeResponse([commit("a")], "page-two"), FakeResponse([commit("b")])]
    calls = []

    class GitClient:
        def _send(self, **kwargs):
            calls.append(kwargs)
            return pages.pop(0)

        def _unwrap_collection(self, response):
            return response.value

        def _deserialize(self, model_type, value):
            return value

    client = object.__new__(AzureDevOpsPullRequests)
    client.git_client = GitClient()

    first_page = await client.get_pull_request_commits(
        "Project", "Repository", 42, page_size=1
    )
    second_page = await client.get_pull_request_commits(
        "Project",
        "Repository",
        42,
        page_size=1,
        continuation_token=first_page["continuation_token"],
    )

    assert [item["commit_id"] for item in first_page["commits"] + second_page["commits"]] == [
        "a",
        "b",
    ]
    assert first_page["has_more"] is True
    assert second_page["has_more"] is False
    assert calls[1]["query_parameters"]["continuationToken"] == "page-two"
    assert calls[0]["route_values"]["pullRequestId"] == 42


@pytest.mark.asyncio
async def test_pull_request_commits_legacy_call_returns_first_page_list():
    pages = [FakeResponse([commit("legacy")])]

    class GitClient:
        def _send(self, **kwargs):
            return pages.pop(0)

        def _unwrap_collection(self, response):
            return response.value

        def _deserialize(self, model_type, value):
            return value

    client = object.__new__(AzureDevOpsPullRequests)
    client.git_client = GitClient()

    result = await client.get_pull_request_commits("Project", "Repository", 42)

    assert [item["commit_id"] for item in result] == ["legacy"]


@pytest.mark.asyncio
async def test_pull_request_comments_preserve_full_anchor_and_iteration_context():
    thread = SimpleNamespace(
        id=1,
        status="active",
        thread_context=SimpleNamespace(
            file_path="src/main.py",
            left_file_start=SimpleNamespace(line=3, offset=4),
            left_file_end=SimpleNamespace(line=3, offset=8),
            right_file_start=SimpleNamespace(line=5, offset=2),
            right_file_end=SimpleNamespace(line=6, offset=1),
        ),
        pull_request_thread_context=SimpleNamespace(
            change_tracking_id=91,
            iteration_context=SimpleNamespace(
                first_comparing_iteration=2,
                second_comparing_iteration=4,
            ),
            tracking_criteria=SimpleNamespace(
                first_comparing_iteration=2,
                second_comparing_iteration=4,
                orig_file_path="src/old.py",
                orig_left_file_start=SimpleNamespace(line=1, offset=3),
                orig_left_file_end=None,
                orig_right_file_start=None,
                orig_right_file_end=SimpleNamespace(line=2, offset=5),
            ),
        ),
        comments=[],
        is_deleted=False,
        last_updated_date=None,
        published_date=None,
    )

    class GitClient:
        def get_threads(self, **kwargs):
            return [thread]

    client = object.__new__(AzureDevOpsPullRequests)
    client.git_client = GitClient()

    result = await client.get_pull_request_comments("Project", "Repository", 42)

    assert result[0]["thread_context"] == {
        "file_path": "src/main.py",
        "left_file_start": {"line": 3, "column": 4},
        "left_file_end": {"line": 3, "column": 8},
        "right_file_start": {"line": 5, "column": 2},
        "right_file_end": {"line": 6, "column": 1},
        "iteration_context": {
            "first_comparing_iteration": 2,
            "second_comparing_iteration": 4,
        },
        "change_tracking_id": 91,
        "tracking_criteria": {
            "first_comparing_iteration": 2,
            "second_comparing_iteration": 4,
            "orig_file_path": "src/old.py",
            "orig_left_file_start": {"line": 1, "column": 3},
            "orig_right_file_end": {"line": 2, "column": 5},
        },
    }


@pytest.mark.asyncio
async def test_pull_request_comments_do_not_invent_absent_anchor_positions():
    thread = SimpleNamespace(
        id=2,
        status="active",
        thread_context=SimpleNamespace(
            file_path="README.md",
            left_file_start=None,
            left_file_end=None,
            right_file_start=None,
            right_file_end=None,
        ),
        pull_request_thread_context=None,
        comments=[],
        is_deleted=False,
        last_updated_date=None,
        published_date=None,
    )

    class GitClient:
        def get_threads(self, **kwargs):
            return [thread]

    client = object.__new__(AzureDevOpsPullRequests)
    client.git_client = GitClient()

    result = await client.get_pull_request_comments("Project", "Repository", 42)

    assert result[0]["thread_context"] == {"file_path": "README.md"}


@pytest.mark.asyncio
async def test_pull_request_comments_keep_iteration_context_without_file_anchor():
    thread = SimpleNamespace(
        id=3,
        status="active",
        thread_context=None,
        pull_request_thread_context=SimpleNamespace(
            change_tracking_id=17,
            iteration_context=SimpleNamespace(
                first_comparing_iteration=1,
                second_comparing_iteration=3,
            ),
            tracking_criteria=None,
        ),
        comments=[],
        is_deleted=False,
        last_updated_date=None,
        published_date=None,
    )

    class GitClient:
        def get_threads(self, **kwargs):
            return [thread]

    client = object.__new__(AzureDevOpsPullRequests)
    client.git_client = GitClient()

    result = await client.get_pull_request_comments("Project", "Repository", 42)

    assert result[0]["thread_context"] == {
        "change_tracking_id": 17,
        "iteration_context": {
            "first_comparing_iteration": 1,
            "second_comparing_iteration": 3,
        },
    }


@pytest.mark.asyncio
async def test_pull_request_iteration_metadata_exposes_commit_ids():
    iterations = [
        SimpleNamespace(
            id=3,
            source_ref_commit=SimpleNamespace(commit_id="source-3"),
            target_ref_commit=SimpleNamespace(commit_id="target-3"),
            common_ref_commit=SimpleNamespace(commit_id="common-3"),
        ),
        SimpleNamespace(
            id=4,
            source_ref_commit=SimpleNamespace(commit_id="source-4"),
            target_ref_commit=SimpleNamespace(commit_id="target-4"),
            common_ref_commit=SimpleNamespace(commit_id="common-4"),
        ),
    ]

    class GitClient:
        def get_pull_request_iterations(self, **kwargs):
            return iterations

    client = object.__new__(AzureDevOpsPullRequests)
    client.git_client = GitClient()

    result = await client.get_pull_request_iterations("Project", "Repository", 42)

    assert result == [
        {
            "iteration_id": 3,
            "source_commit_id": "source-3",
            "target_commit_id": "target-3",
            "common_commit_id": "common-3",
        },
        {
            "iteration_id": 4,
            "source_commit_id": "source-4",
            "target_commit_id": "target-4",
            "common_commit_id": "common-4",
        },
    ]
