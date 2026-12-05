import logging
from typing import List, Dict, Any, Optional
from azure.devops.connection import Connection
from azure.devops.v7_1.git.models import GitPullRequestSearchCriteria
from .decorators import azure_devops_error_handler
from .pagination import decode_continuation_token, encode_continuation_token

logging.basicConfig(level=logging.INFO)

_PULL_REQUEST_COMMITS_LOCATION_ID = "52823034-34a8-4576-922c-8d8b77e9e4c4"


class AzureDevOpsPullRequests:
    def __init__(self, connection: Connection):
        self.connection = connection
        try:
            self.git_client = self.connection.clients.get_git_client()
            logging.info("Successfully initialized pull requests client")
        except Exception as e:
            logging.error(f"Failed to initialize pull requests client: {str(e)}")
            raise

    @azure_devops_error_handler
    async def list_pull_requests(self, project: str, repository_id: str, 
                                status: str = "active", limit: int = 50) -> List[Dict[str, Any]]:
        """List pull requests in a repository"""
        if not project:
            raise ValueError("Project name is required")
        if not repository_id:
            raise ValueError("Repository ID or name is required")
            
        # Ensure limit is within reasonable bounds
        limit = min(max(limit, 1), 200)
        
        # Map status to API enum values
        status_map = {
            "active": "active",
            "completed": "completed", 
            "abandoned": "abandoned",
            "all": "all"
        }
        api_status = status_map.get(status.lower(), "active")
        
        search_criteria = GitPullRequestSearchCriteria(
            status=api_status,
            target_ref_name=None,
            source_ref_name=None,
            creator_id=None,
            reviewer_id=None
        )
        
        pull_requests = self.git_client.get_pull_requests(
            repository_id=repository_id,
            project=project,
            search_criteria=search_criteria,
            max_comment_length=100,
            skip=0,
            top=limit
        )
        
        return [self._serialize_pull_request(pr) for pr in pull_requests]

    @azure_devops_error_handler
    async def get_pull_request(self, project: str, repository_id: str, pull_request_id: int) -> Dict[str, Any]:
        """Get details of a specific pull request"""
        if not project:
            raise ValueError("Project name is required")
        if not repository_id:
            raise ValueError("Repository ID or name is required")
        if not pull_request_id or pull_request_id <= 0:
            raise ValueError("Valid pull request ID is required")
            
        pull_request = self.git_client.get_pull_request(
            repository_id=repository_id,
            project=project,
            pull_request_id=pull_request_id,
            max_comment_length=1000,
            include_commits=True,
            include_work_item_refs=True
        )
        
        return self._serialize_pull_request_detailed(pull_request)

    @azure_devops_error_handler
    async def get_pull_request_commits(
        self,
        project: str,
        repository_id: str,
        pull_request_id: int,
        limit: int = 50,
        page_size: Optional[int] = None,
        continuation_token: Optional[str] = None,
    ) -> Any:
        """Get commits for a PR, with opt-in continuation-page metadata."""
        if not project:
            raise ValueError("Project name is required")
        if not repository_id:
            raise ValueError("Repository ID or name is required")
        if not pull_request_id or pull_request_id <= 0:
            raise ValueError("Valid pull request ID is required")

        page_mode = page_size is not None or continuation_token is not None
        top = page_size if page_size is not None else limit
        top = min(max(top, 1), 200)
        query_parameters = {"$top": top}
        if continuation_token:
            query_parameters["continuationToken"] = decode_continuation_token(
                continuation_token
            )
        response = self.git_client._send(
            http_method="GET",
            location_id=_PULL_REQUEST_COMMITS_LOCATION_ID,
            version="7.1-preview.1",
            route_values={
                "project": project,
                "repositoryId": repository_id,
                "pullRequestId": pull_request_id,
            },
            query_parameters=query_parameters,
        )
        commits = self.git_client._deserialize(
            "[GitCommitRef]", self.git_client._unwrap_collection(response)
        )
        serialized = [self._serialize_commit(commit) for commit in commits or []]

        if not page_mode:
            return serialized
        next_token = response.headers.get("x-ms-continuationtoken")
        return {
            "commits": serialized,
            "continuation_token": encode_continuation_token(next_token) if next_token else None,
            "has_more": bool(next_token),
        }

    @azure_devops_error_handler
    async def get_pull_request_iterations(
        self, project: str, repository_id: str, pull_request_id: int
    ) -> List[Dict[str, Any]]:
        """Get source, target, and common commit IDs for each PR iteration."""
        if not project:
            raise ValueError("Project name is required")
        if not repository_id:
            raise ValueError("Repository ID or name is required")
        if not pull_request_id or pull_request_id <= 0:
            raise ValueError("Valid pull request ID is required")

        iterations = self.git_client.get_pull_request_iterations(
            repository_id=repository_id,
            pull_request_id=pull_request_id,
            project=project,
            include_commits=False,
        )
        return [
            {
                "iteration_id": iteration.id,
                "source_commit_id": self._commit_id(
                    getattr(iteration, "source_ref_commit", None)
                ),
                "target_commit_id": self._commit_id(
                    getattr(iteration, "target_ref_commit", None)
                ),
                "common_commit_id": self._commit_id(
                    getattr(iteration, "common_ref_commit", None)
                ),
            }
            for iteration in iterations or []
        ]

    @azure_devops_error_handler
    async def create_pull_request(self, project: str, repository_id: str, 
                                 title: str, description: str,
                                 source_branch: str, target_branch: str,
                                 reviewers: Optional[List[str]] = None) -> Dict[str, Any]:
        """Create a new pull request"""
        if not project:
            raise ValueError("Project name is required")
        if not repository_id:
            raise ValueError("Repository ID or name is required")
        if not title:
            raise ValueError("Title is required")
        if not source_branch:
            raise ValueError("Source branch is required")
        if not target_branch:
            raise ValueError("Target branch is required")
            
        # Prepare source and target refs
        source_ref = f"refs/heads/{source_branch}" if not source_branch.startswith("refs/") else source_branch
        target_ref = f"refs/heads/{target_branch}" if not target_branch.startswith("refs/") else target_branch
        
        # Prepare reviewers if provided
        pr_reviewers = []
        if reviewers:
            for reviewer in reviewers:
                pr_reviewers.append({
                    "id": reviewer,
                    "displayName": reviewer,
                    "uniqueName": reviewer
                })
        
        # Create pull request object
        pr_data = {
            "sourceRefName": source_ref,
            "targetRefName": target_ref,
            "title": title,
            "description": description if description else "",
            "reviewers": pr_reviewers
        }
        
        pull_request = self.git_client.create_pull_request(
            git_pull_request_to_create=pr_data,
            repository_id=repository_id,
            project=project
        )
        
        return self._serialize_pull_request_detailed(pull_request)

    @azure_devops_error_handler
    async def get_pull_request_comments(self, project: str, repository_id: str, 
                                      pull_request_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        """Get comments/threads for a pull request"""
        if not project:
            raise ValueError("Project name is required")
        if not repository_id:
            raise ValueError("Repository ID or name is required")
        if not pull_request_id or pull_request_id <= 0:
            raise ValueError("Valid pull request ID is required")
            
        # Ensure limit is within reasonable bounds
        limit = min(max(limit, 1), 200)
        
        threads = self.git_client.get_threads(
            repository_id=repository_id,
            project=project,
            pull_request_id=pull_request_id,
            iteration=None,
            base_iteration=None
        )
        
        # Limit results
        limited_threads = threads[:limit] if threads else []
        
        return [self._serialize_thread(thread) for thread in limited_threads]

    @azure_devops_error_handler
    async def update_pull_request(self, project: str, repository_id: str, 
                                 pull_request_id: int, **fields) -> Dict[str, Any]:
        """Update a pull request (title, description, status, etc.)"""
        if not project:
            raise ValueError("Project name is required")
        if not repository_id:
            raise ValueError("Repository ID or name is required")
        if not pull_request_id or pull_request_id <= 0:
            raise ValueError("Valid pull request ID is required")
        if not fields:
            raise ValueError("At least one field to update is required")
            
        # Build update object with only provided fields
        update_data = {}
        
        if 'title' in fields and fields['title']:
            update_data['title'] = fields['title']
        if 'description' in fields and fields['description']:
            update_data['description'] = fields['description']
        if 'status' in fields and fields['status']:
            # Map friendly status names to API values
            status_map = {
                "active": "active",
                "completed": "completed",
                "abandoned": "abandoned"
            }
            update_data['status'] = status_map.get(fields['status'].lower(), fields['status'])
        
        pull_request = self.git_client.update_pull_request(
            git_pull_request_to_update=update_data,
            repository_id=repository_id,
            project=project,
            pull_request_id=pull_request_id
        )
        
        return self._serialize_pull_request_detailed(pull_request)

    def _serialize_pull_request(self, pr) -> Dict[str, Any]:
        """Convert GitPullRequest to dictionary (basic info)"""
        return {
            "pull_request_id": pr.pull_request_id,
            "title": pr.title,
            "description": pr.description,
            "status": pr.status,
            "creation_date": pr.creation_date.isoformat() if pr.creation_date else None,
            "source_ref_name": pr.source_ref_name,
            "target_ref_name": pr.target_ref_name,
            "created_by": {
                "display_name": pr.created_by.display_name if pr.created_by else None,
                "unique_name": pr.created_by.unique_name if pr.created_by else None,
                "id": pr.created_by.id if pr.created_by else None
            } if pr.created_by else None,
            "repository": {
                "id": pr.repository.id if pr.repository else None,
                "name": pr.repository.name if pr.repository else None
            } if pr.repository else None,
            "url": pr.url if hasattr(pr, 'url') else None,
            "is_draft": pr.is_draft if hasattr(pr, 'is_draft') else False
        }

    def _serialize_pull_request_detailed(self, pr) -> Dict[str, Any]:
        """Convert GitPullRequest to dictionary (detailed info)"""
        basic_info = self._serialize_pull_request(pr)
        
        # Add detailed information
        basic_info.update({
            "closed_date": pr.closed_date.isoformat() if hasattr(pr, 'closed_date') and pr.closed_date else None,
            "merge_status": pr.merge_status if hasattr(pr, 'merge_status') else None,
            "merge_id": pr.merge_id if hasattr(pr, 'merge_id') else None,
            "last_merge_source_commit": {
                "commit_id": pr.last_merge_source_commit.commit_id if hasattr(pr, 'last_merge_source_commit') and pr.last_merge_source_commit else None
            } if hasattr(pr, 'last_merge_source_commit') and pr.last_merge_source_commit else None,
            "last_merge_target_commit": {
                "commit_id": pr.last_merge_target_commit.commit_id if hasattr(pr, 'last_merge_target_commit') and pr.last_merge_target_commit else None
            } if hasattr(pr, 'last_merge_target_commit') and pr.last_merge_target_commit else None,
            "reviewers": [
                {
                    "display_name": reviewer.display_name if hasattr(reviewer, 'display_name') else None,
                    "unique_name": reviewer.unique_name if hasattr(reviewer, 'unique_name') else None,
                    "id": reviewer.id if hasattr(reviewer, 'id') else None,
                    "vote": reviewer.vote if hasattr(reviewer, 'vote') else 0,
                    "is_required": reviewer.is_required if hasattr(reviewer, 'is_required') else False
                }
                for reviewer in pr.reviewers
            ] if hasattr(pr, 'reviewers') and pr.reviewers else [],
            "work_item_refs": [
                {
                    "id": ref.id if hasattr(ref, 'id') else None,
                    "url": ref.url if hasattr(ref, 'url') else None
                }
                for ref in pr.work_item_refs
            ] if hasattr(pr, 'work_item_refs') and pr.work_item_refs else []
        })
        
        return basic_info

    def _serialize_thread(self, thread) -> Dict[str, Any]:
        """Convert GitPullRequestCommentThread to dictionary"""
        serialized = {
            "id": thread.id,
            "status": thread.status if hasattr(thread, 'status') else None,
            "thread_context": {
                "file_path": thread.thread_context.file_path if hasattr(thread, 'thread_context') and thread.thread_context and hasattr(thread.thread_context, 'file_path') else None,
                "left_file_start": {
                    "line": thread.thread_context.left_file_start.line if hasattr(thread, 'thread_context') and thread.thread_context and hasattr(thread.thread_context, 'left_file_start') and thread.thread_context.left_file_start else None
                } if hasattr(thread, 'thread_context') and thread.thread_context and hasattr(thread.thread_context, 'left_file_start') else None,
                "right_file_start": {
                    "line": thread.thread_context.right_file_start.line if hasattr(thread, 'thread_context') and thread.thread_context and hasattr(thread.thread_context, 'right_file_start') and thread.thread_context.right_file_start else None
                } if hasattr(thread, 'thread_context') and thread.thread_context and hasattr(thread.thread_context, 'right_file_start') else None
            } if hasattr(thread, 'thread_context') and thread.thread_context else None,
            "comments": [
                {
                    "id": comment.id if hasattr(comment, 'id') else None,
                    "content": comment.content if hasattr(comment, 'content') else None,
                    "published_date": comment.published_date.isoformat() if hasattr(comment, 'published_date') and comment.published_date else None,
                    "last_updated_date": comment.last_updated_date.isoformat() if hasattr(comment, 'last_updated_date') and comment.last_updated_date else None,
                    "author": {
                        "display_name": comment.author.display_name if hasattr(comment, 'author') and comment.author and hasattr(comment.author, 'display_name') else None,
                        "unique_name": comment.author.unique_name if hasattr(comment, 'author') and comment.author and hasattr(comment.author, 'unique_name') else None,
                        "id": comment.author.id if hasattr(comment, 'author') and comment.author and hasattr(comment.author, 'id') else None
                    } if hasattr(comment, 'author') and comment.author else None,
                    "comment_type": comment.comment_type if hasattr(comment, 'comment_type') else None
                }
                for comment in thread.comments
            ] if hasattr(thread, 'comments') and thread.comments else [],
            "is_deleted": thread.is_deleted if hasattr(thread, 'is_deleted') else False,
            "last_updated_date": thread.last_updated_date.isoformat() if hasattr(thread, 'last_updated_date') and thread.last_updated_date else None,
            "published_date": thread.published_date.isoformat() if hasattr(thread, 'published_date') and thread.published_date else None
        }
        context = serialized["thread_context"]
        pr_context = getattr(thread, "pull_request_thread_context", None)
        source_context = getattr(thread, "thread_context", None)
        if context is None and pr_context:
            context = {}
            serialized["thread_context"] = context
        if context is not None:
            if source_context is not None:
                if context.get("file_path") is None:
                    context.pop("file_path", None)
                for position_name in (
                    "left_file_start",
                    "left_file_end",
                    "right_file_start",
                    "right_file_end",
                ):
                    position = getattr(source_context, position_name, None)
                    if position is None:
                        context.pop(position_name, None)
                    else:
                        context[position_name] = self._serialize_position(position)

            if pr_context:
                change_tracking_id = getattr(pr_context, "change_tracking_id", None)
                if change_tracking_id is not None:
                    context["change_tracking_id"] = change_tracking_id
                iteration_context = getattr(pr_context, "iteration_context", None)
                if iteration_context:
                    comparison = {
                        key: getattr(iteration_context, key, None)
                        for key in (
                            "first_comparing_iteration",
                            "second_comparing_iteration",
                        )
                        if getattr(iteration_context, key, None) is not None
                    }
                    if comparison:
                        context["iteration_context"] = comparison
                tracking_criteria = getattr(pr_context, "tracking_criteria", None)
                if tracking_criteria:
                    criteria = {}
                    for key in (
                        "first_comparing_iteration",
                        "second_comparing_iteration",
                        "orig_file_path",
                    ):
                        value = getattr(tracking_criteria, key, None)
                        if value is not None:
                            criteria[key] = value
                    for key in (
                        "orig_left_file_start",
                        "orig_left_file_end",
                        "orig_right_file_start",
                        "orig_right_file_end",
                    ):
                        position = getattr(tracking_criteria, key, None)
                        if position is not None:
                            criteria[key] = self._serialize_position(position)
                    if criteria:
                        context["tracking_criteria"] = criteria

        return serialized

    @staticmethod
    def _serialize_position(position) -> Dict[str, Any]:
        serialized = {}
        line = getattr(position, "line", None)
        column = getattr(position, "offset", None)
        if line is not None:
            serialized["line"] = line
        if column is not None:
            serialized["column"] = column
        return serialized

    @staticmethod
    def _commit_id(commit) -> Optional[str]:
        return getattr(commit, "commit_id", None) if commit else None

    def _serialize_commit(self, commit) -> Dict[str, Any]:
        return {
            "commit_id": getattr(commit, "commit_id", None),
            "author": {
                "name": getattr(commit.author, "name", None),
                "email": getattr(commit.author, "email", None),
                "date": commit.author.date.isoformat()
                if getattr(commit.author, "date", None)
                else None,
            }
            if getattr(commit, "author", None)
            else None,
            "committer": {
                "name": getattr(commit.committer, "name", None),
                "email": getattr(commit.committer, "email", None),
                "date": commit.committer.date.isoformat()
                if getattr(commit.committer, "date", None)
                else None,
            }
            if getattr(commit, "committer", None)
            else None,
            "comment": getattr(commit, "comment", None),
            "url": getattr(commit, "url", None),
            "remote_url": getattr(commit, "remote_url", None),
        }