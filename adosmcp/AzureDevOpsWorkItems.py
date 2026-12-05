import logging
from html import escape
from html.parser import HTMLParser
from typing import List, Dict, Any, Optional
from azure.devops.connection import Connection
from azure.devops.exceptions import AzureDevOpsServiceError
from azure.devops.v7_1.work_item_tracking.models import Wiql, WorkItem, JsonPatchOperation
from .decorators import azure_devops_error_handler, rate_limit, request_size_limit
from .pagination import decode_continuation_token, encode_continuation_token

logging.basicConfig(level=logging.INFO)

_SAFE_RENDERED_TAGS = {
    "b", "blockquote", "br", "code", "em", "i", "li", "ol", "p", "pre",
    "strong", "u", "ul",
}
_BLOCKED_RENDERED_TAGS = {"embed", "iframe", "object", "script", "style"}


class _RenderedHtmlSanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self.blocked_tags: List[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in _BLOCKED_RENDERED_TAGS:
            self.blocked_tags.append(tag)
        elif not self.blocked_tags and tag in _SAFE_RENDERED_TAGS:
            self.parts.append(f"<{tag}>")

    def handle_endtag(self, tag):
        if tag in _BLOCKED_RENDERED_TAGS:
            if self.blocked_tags and self.blocked_tags[-1] == tag:
                self.blocked_tags.pop()
        elif not self.blocked_tags and tag in _SAFE_RENDERED_TAGS and tag != "br":
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.blocked_tags:
            self.parts.append(escape(data, quote=False))

    def handle_entityref(self, name):
        if not self.blocked_tags:
            self.parts.append(f"&{name};")

    def handle_charref(self, name):
        if not self.blocked_tags:
            self.parts.append(f"&#{name};")


def _sanitize_rendered_html(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    parser = _RenderedHtmlSanitizer()
    parser.feed(value)
    parser.close()
    return "".join(parser.parts)


class AzureDevOpsWorkItems:
    def __init__(self, connection: Connection):
        self.connection = connection
        try:
            self.wit_client = self.connection.clients.get_work_item_tracking_client()
            logging.info("Successfully initialized work item tracking client")
        except Exception as e:
            logging.error(f"Failed to initialize work item tracking client: {str(e)}")
            raise

    @rate_limit(requests_per_minute=30)
    @azure_devops_error_handler
    async def get_work_item_comments(
        self,
        project: str,
        work_item_id: int,
        limit: int = 50,
        order: Optional[str] = None,
        page_size: Optional[int] = None,
        continuation_token: Optional[str] = None,
        include_rendered: bool = False,
    ) -> Any:
        """Get comments; page metadata and rendered fields are opt-in."""
        if not project:
            raise ValueError("Project name is required")
        if not work_item_id or work_item_id <= 0:
            raise ValueError("Valid work item ID is required")

        if order is not None:
            normalized_order = order.lower()
            order_map = {
                "asc": "asc",
                "ascending": "asc",
                "desc": "desc",
                "descending": "desc",
            }
            if normalized_order not in order_map:
                raise ValueError("Order must be ascending or descending")
            order = order_map[normalized_order]

        effective_limit = page_size if page_size is not None else limit
        effective_limit = min(max(effective_limit, 1), 200)
        request_token = decode_continuation_token(continuation_token) if continuation_token else None
        page_mode = page_size is not None or continuation_token is not None
        response_kwargs = {
            "project": project,
            "work_item_id": work_item_id,
            "top": effective_limit,
        }
        if order is not None:
            response_kwargs["order"] = order
        if request_token is not None:
            response_kwargs["continuation_token"] = request_token
        if include_rendered:
            response_kwargs["expand"] = "all"

        try:
            response = self.wit_client.get_comments(**response_kwargs)
        except AzureDevOpsServiceError as error:
            details = []
            status = getattr(error, "status_code", None)
            code = getattr(error, "code", None)
            if isinstance(status, int) and status > 0:
                details.append(f"HTTP {status}")
            try:
                numeric_code = int(code)
            except (TypeError, ValueError):
                numeric_code = 0
            if numeric_code != 0:
                details.append(f"error code {numeric_code}")
            suffix = f" ({', '.join(details)})" if details else ""
            raise RuntimeError(f"Unable to retrieve work item comments{suffix}") from None
        except Exception:
            raise RuntimeError("Unable to retrieve work item comments") from None

        comments = []
        for comment in getattr(response, "comments", None) or []:
            item = {
                "id": getattr(comment, "id", None),
                "text": getattr(comment, "text", None),
            }
            if include_rendered:
                item["format"] = self._normalize_comment_format(getattr(comment, "format", None))
                item["rendered_html"] = _sanitize_rendered_html(
                    getattr(comment, "rendered_text", None)
                )
                item["mentions"] = self._summarize_mentions(
                    getattr(comment, "mentions", None)
                )
            comments.append(item)

        if not page_mode:
            return comments

        next_token = getattr(response, "continuation_token", None)
        return {
            "comments": comments,
            "continuation_token": encode_continuation_token(next_token) if next_token else None,
            "has_more": bool(next_token),
        }

    @staticmethod
    def _normalize_comment_format(value: Any) -> str:
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"html", "markdown", "plaintext", "plain_text"}:
                return "plain_text" if normalized in {"plaintext", "plain_text"} else normalized
        return "unknown"

    @staticmethod
    def _summarize_mentions(mentions: Any) -> List[Dict[str, Any]]:
        counts = {}
        for mention in mentions or []:
            mention_type = (
                getattr(mention, "type", None)
                or getattr(mention, "mention_type", None)
                or getattr(mention, "artifact_type", None)
            )
            mention_type = str(mention_type).lower() if mention_type else "unknown"
            counts[mention_type] = counts.get(mention_type, 0) + 1
        return [
            {"type": mention_type, "count": count}
            for mention_type, count in sorted(counts.items())
        ]

    @rate_limit(requests_per_minute=30)
    @azure_devops_error_handler
    async def list_work_items(
        self,
        project: str,
        query: Optional[str] = None,
        limit: int = 50,
        fields: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """List work items from a project with pagination support"""
        if not project:
            raise ValueError("Project name is required")
        field_projection = self._normalize_field_projection(fields)
            
        if not query:
            # Dynamic query that works with any project
            query = f"SELECT [System.Id], [System.Title], [System.State], [System.AssignedTo], [System.WorkItemType] FROM WorkItems WHERE [System.TeamProject] = '{project}'"
        
        logging.info("Executing WIQL query for work items")
        wiql = Wiql(query=query)
        result = self.wit_client.query_by_wiql(wiql)
        
        if not result.work_items:
            logging.info(f"No work items found for project {project}")
            return []
        
        # Get work item IDs from the query result, limited to prevent hanging
        work_item_ids = [wi.id for wi in result.work_items[:limit]]
        logging.info(f"Found {len(work_item_ids)} work items to process")
        
        # Process work items in small batches to avoid URL length limits
        batch_size = 20  # Smaller batch size to ensure stability
        work_items = []
        
        for i in range(0, len(work_item_ids), batch_size):
            batch_ids = work_item_ids[i:i + batch_size]
            logging.info(f"Processing batch {i//batch_size + 1}: {len(batch_ids)} items")
            request_options = {
                "ids": batch_ids,
                "project": project,
                "expand": "Fields",
            }
            if field_projection is not None:
                request_options["fields"] = field_projection
            work_items.extend(self.wit_client.get_work_items(**request_options))

        work_items_by_id = {work_item.id: work_item for work_item in work_items}
        missing_ids = [
            work_item_id for work_item_id in work_item_ids
            if work_item_id not in work_items_by_id
        ]
        if missing_ids:
            raise RuntimeError(
                f"Azure DevOps omitted {len(missing_ids)} work item(s) from the result"
            )
        work_items = [work_items_by_id[work_item_id] for work_item_id in work_item_ids]
        return [
            self._serialize_work_item(wi, field_projection)
            for wi in work_items
        ]

    @rate_limit(requests_per_minute=30)
    @azure_devops_error_handler
    async def get_work_items_by_ids(
        self,
        work_item_ids: List[int],
        fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Read a bounded batch of IDs and report IDs omitted by Azure DevOps."""
        if not work_item_ids:
            raise ValueError("At least one work item ID is required")
        if len(work_item_ids) > 200:
            raise ValueError("At most 200 work item IDs can be requested")
        if any(not isinstance(item_id, int) or isinstance(item_id, bool) or item_id <= 0 for item_id in work_item_ids):
            raise ValueError("Work item IDs must be positive integers")
        if len(set(work_item_ids)) != len(work_item_ids):
            raise ValueError("Work item IDs must be unique")

        field_projection = self._normalize_field_projection(fields)
        request_options = {
            "ids": work_item_ids,
            "error_policy": "Omit",
            "expand": "Fields",
        }
        if field_projection is not None:
            request_options["fields"] = field_projection
        work_items = self.wit_client.get_work_items(**request_options)
        items_by_id = {item.id: item for item in work_items}
        ordered_ids = [item_id for item_id in work_item_ids if item_id in items_by_id]
        missing_ids = [item_id for item_id in work_item_ids if item_id not in items_by_id]
        items = [
            self._serialize_work_item(items_by_id[item_id], field_projection)
            for item_id in ordered_ids
        ]
        return {
            "items": items,
            "missing_ids": missing_ids,
            "complete": not missing_ids,
        }

    @rate_limit(requests_per_minute=60)
    @azure_devops_error_handler
    async def get_work_item(self, work_item_id: int) -> Dict[str, Any]:
        """Get a specific work item by ID"""
        if not work_item_id or work_item_id <= 0:
            raise ValueError("Valid work item ID is required")
            
        work_item = self.wit_client.get_work_item(id=work_item_id, expand="All")
        return self._serialize_work_item(work_item)

    @request_size_limit(max_size_mb=5)
    @rate_limit(requests_per_minute=20)
    @azure_devops_error_handler
    async def create_work_item(self, project: str, work_item_type: str, title: str, 
                             description: Optional[str] = None, **fields) -> Dict[str, Any]:
        """Create a new work item"""
        if not project:
            raise ValueError("Project name is required")
        if not work_item_type:
            raise ValueError("Work item type is required")
        if not title:
            raise ValueError("Title is required")
            
        document = []
        
        document.append(JsonPatchOperation(
            op="add",
            path="/fields/System.Title",
            value=title
        ))
        
        if description:
            document.append(JsonPatchOperation(
                op="add",
                path="/fields/System.Description",
                value=description
            ))
        
        for field_name, field_value in fields.items():
            if field_value:  # Only add non-empty values
                document.append(JsonPatchOperation(
                    op="add",
                    path=f"/fields/{field_name}",
                    value=field_value
                ))
        
        work_item = self.wit_client.create_work_item(
            document=document,
            project=project,
            type=work_item_type
        )
        
        return self._serialize_work_item(work_item)

    @request_size_limit(max_size_mb=5)
    @rate_limit(requests_per_minute=20)
    @azure_devops_error_handler
    async def update_work_item(self, work_item_id: int, **fields) -> Dict[str, Any]:
        """Update an existing work item"""
        if not work_item_id or work_item_id <= 0:
            raise ValueError("Valid work item ID is required")
        if not fields:
            raise ValueError("At least one field to update is required")
            
        document = []
        
        for field_name, field_value in fields.items():
            if field_value:  # Only update non-empty values
                document.append(JsonPatchOperation(
                    op="replace",
                    path=f"/fields/{field_name}",
                    value=field_value
                ))
        
        if not document:
            raise ValueError("No valid fields provided for update")
            
        work_item = self.wit_client.update_work_item(
            document=document,
            id=work_item_id
        )
        
        return self._serialize_work_item(work_item)

    @staticmethod
    def _normalize_field_projection(fields: Optional[List[str]]) -> Optional[List[str]]:
        if fields is None:
            return None
        if not fields or len(fields) > 100:
            raise ValueError("Field projection must contain between 1 and 100 fields")
        normalized = []
        seen = set()
        for field in fields:
            if not isinstance(field, str) or not field.strip():
                raise ValueError("Field names must be non-empty strings")
            field_name = field.strip()
            if field_name not in seen:
                normalized.append(field_name)
                seen.add(field_name)
        return normalized

    @staticmethod
    def _serialize_projected_field(value: Any) -> Any:
        identity_keys = {
            "displayName": "display_name",
            "uniqueName": "unique_name",
            "id": "id",
        }
        if isinstance(value, dict) and any(key in value for key in identity_keys):
            return {
                output_key: value[input_key]
                for input_key, output_key in identity_keys.items()
                if value.get(input_key) is not None
            }
        if any(hasattr(value, attribute) for attribute in ("display_name", "unique_name")):
            identity = {
                "display_name": getattr(value, "display_name", None),
                "unique_name": getattr(value, "unique_name", None),
                "id": getattr(value, "id", None),
            }
            return {key: item for key, item in identity.items() if item is not None}
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return value

    def _serialize_work_item(
        self,
        work_item: WorkItem,
        field_projection: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Convert WorkItem to dictionary with essential fields only"""
        try:
            # Extract key fields safely
            fields = work_item.fields if work_item.fields else {}
            
            # Get essential field values
            title = fields.get("System.Title", "")
            state = fields.get("System.State", "")
            work_item_type = fields.get("System.WorkItemType", "")
            assigned_to = fields.get("System.AssignedTo", {})
            
            # Handle assigned_to which can be a complex object
            assigned_to_name = ""
            if assigned_to:
                if isinstance(assigned_to, dict):
                    assigned_to_name = assigned_to.get("displayName", assigned_to.get("uniqueName", ""))
                else:
                    assigned_to_name = str(assigned_to)
            
            serialized = {
                "id": work_item.id,
                "title": title,
                "state": state,
                "work_item_type": work_item_type,
                "assigned_to": assigned_to_name,
                "url": work_item.url,
                "rev": work_item.rev
            }
            if field_projection is not None:
                serialized["fields"] = {
                    field_name: self._serialize_projected_field(fields[field_name])
                    for field_name in field_projection
                    if field_name in fields
                }
            return serialized
        except Exception as e:
            logging.error(f"Error serializing work item {work_item.id}: {e}")
            if field_projection is not None:
                raise RuntimeError("Unable to serialize projected work item") from e
            # Return minimal info if serialization fails
            return {
                "id": work_item.id,
                "title": "Error loading work item",
                "state": "Unknown",
                "work_item_type": "Unknown",
                "assigned_to": "",
                "url": work_item.url if work_item.url else "",
                "rev": work_item.rev if work_item.rev else 0
            }