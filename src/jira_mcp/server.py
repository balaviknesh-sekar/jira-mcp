from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from mcp.server.fastmcp import FastMCP

logger = logging.getLogger(__name__)

mcp = FastMCP("jira-mcp")

# Load from environment variables (required - no defaults for security)
FIXED_SITE_URL = os.getenv("JIRA_SITE_URL") or os.getenv("ATLASSIAN_SITE_URL")
FIXED_PROJECT_KEY = os.getenv("JIRA_PROJECT_KEY") or os.getenv("ATLASSIAN_PROJECT_KEY")
FIXED_BOARD_ID_STR = os.getenv("JIRA_BOARD_ID") or os.getenv("ATLASSIAN_BOARD_ID")
ACCEPTANCE_CRITERIA_FIELD_ID = "customfield_10903"

# Validate environment variables on module load
if not FIXED_SITE_URL:
    raise RuntimeError(
        "Missing required environment variable: JIRA_SITE_URL or ATLASSIAN_SITE_URL. "
        "Cannot initialize Jira MCP server."
    )
if not FIXED_PROJECT_KEY:
    raise RuntimeError(
        "Missing required environment variable: JIRA_PROJECT_KEY or ATLASSIAN_PROJECT_KEY. "
        "Cannot initialize Jira MCP server."
    )
if not FIXED_BOARD_ID_STR:
    raise RuntimeError(
        "Missing required environment variable: JIRA_BOARD_ID or ATLASSIAN_BOARD_ID. "
        "Cannot initialize Jira MCP server."
    )

try:
    FIXED_BOARD_ID = int(FIXED_BOARD_ID_STR)
except ValueError:
    raise RuntimeError(
        f"Invalid JIRA_BOARD_ID value: {FIXED_BOARD_ID_STR}. Must be an integer."
    )
ALL_CURRENT_SPRINT_STORIES_JQL = (
    f'project = "{FIXED_PROJECT_KEY}" '
    'AND issuetype = Story '
    'AND status != "Ready for Production" '
    "ORDER BY Rank ASC"
)
ACTIVE_SPRINT_STORIES_JQL = (
    f'project = "{FIXED_PROJECT_KEY}" '
    'AND assignee = currentUser() '
    'AND issuetype = Story '
    'AND status != "Ready for Production" '
    "ORDER BY Rank ASC"
)


@dataclass(frozen=True)
class JiraConfig:
    site_url: str
    email: str
    api_token: str


def _read_env(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return None


def load_config() -> JiraConfig:
    site_url = _read_env("ATLASSIAN_SITE_URL", "JIRA_SITE_URL", "JIRA_BASE_URL")
    email = _read_env("ATLASSIAN_EMAIL", "JIRA_EMAIL_ID")
    api_token = _read_env("ATLASSIAN_API_TOKEN", "JIRA_API_KEY")

    missing = [
        label
        for label, value in (
            ("site URL", site_url),
            ("email", email),
            ("API token", api_token),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(
            "Missing Jira environment variables: "
            + ", ".join(missing)
            + ". Set ATLASSIAN_SITE_URL, ATLASSIAN_EMAIL, and ATLASSIAN_API_TOKEN "
            + "(or the JIRA_* fallbacks)."
        )

    # Enforce HTTPS protocol for security
    if not site_url.startswith("https://"):
        raise RuntimeError(
            f"Jira site URL must use HTTPS protocol for security. Got: {site_url}"
        )

    return JiraConfig(
        site_url=site_url.rstrip("/"),
        email=email,
        api_token=api_token,
    )


def jira_get(
    config: JiraConfig,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    force_fixed_site: bool = False,
) -> dict[str, Any]:
    site_url = FIXED_SITE_URL if force_fixed_site else config.site_url
    try:
        response = requests.get(
            f"{site_url}{path}",
            auth=(config.email, config.api_token),
            headers={"Accept": "application/json"},
            params=params,
            timeout=30,
        )
        response.raise_for_status()
        return response.json()
    except requests.HTTPError as e:
        # Log actual error but return sanitized message
        logger.error(f"Jira API HTTP error: {e.response.status_code}")
        raise RuntimeError(f"Jira API request failed with status {e.response.status_code}") from None
    except requests.RequestException as e:
        logger.error(f"Jira API request error: {type(e).__name__}")
        raise RuntimeError("Failed to connect to Jira API") from None


def jira_post(
    config: JiraConfig,
    path: str,
    *,
    payload: dict[str, Any],
    force_fixed_site: bool = False,
) -> dict[str, Any]:
    site_url = FIXED_SITE_URL if force_fixed_site else config.site_url
    try:
        response = requests.post(
            f"{site_url}{path}",
            auth=(config.email, config.api_token),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            json=payload,
            timeout=30,
        )
        response.raise_for_status()
        return response.json()
    except requests.HTTPError as e:
        logger.error(f"Jira API HTTP error: {e.response.status_code}")
        raise RuntimeError(f"Jira API request failed with status {e.response.status_code}") from None
    except requests.RequestException as e:
        logger.error(f"Jira API request error: {type(e).__name__}")
        raise RuntimeError("Failed to connect to Jira API") from None


def jira_get_binary(
    config: JiraConfig,
    url: str,
) -> requests.Response:
    """GET a binary resource (e.g. attachment content) with auth and streaming."""
    try:
        response = requests.get(
            url,
            auth=(config.email, config.api_token),
            headers={"Accept": "*/*"},
            stream=True,
            timeout=60,
        )
        response.raise_for_status()
        return response
    except requests.HTTPError as e:
        logger.error(f"Jira API HTTP error: {e.response.status_code}")
        raise RuntimeError(f"Failed to download resource (HTTP {e.response.status_code})") from None
    except requests.RequestException as e:
        logger.error(f"Jira API request error: {type(e).__name__}")
        raise RuntimeError("Failed to download resource") from None


def is_image_mime(mime_type: str | None) -> bool:
    return bool(mime_type) and mime_type.lower().startswith("image/")


def validate_issue_key(issue_key: str) -> str:
    """Validate and normalize a Jira issue key.
    
    Raises ValueError if the key format is invalid.
    Returns the normalized (uppercase) key.
    """
    key = issue_key.strip().upper()
    
    # Standard Jira issue key format: PROJECT-NUMBER (e.g., FXDOMAIN-123)
    if not re.match(r"^[A-Z][A-Z0-9]+-\d+$", key):
        raise ValueError(
            f"Invalid issue key format: {key}. "
            f"Expected format: PROJECT-NUMBER (e.g., FXDOMAIN-123)"
        )
    
    return key


def sanitize_filename(filename: str, fallback_name: str = "attachment") -> str:
    """Sanitize a filename to prevent path traversal attacks.
    
    Removes potentially dangerous characters and ensures the filename
    doesn't escape the intended directory.
    """
    # Use Path.name to extract just the filename component
    safe_name = Path(filename).name
    
    # Remove any remaining potentially dangerous characters
    # Allow only alphanumeric, dots, hyphens, underscores, and spaces
    safe_name = re.sub(r"[^\w\s.-]", "", safe_name)
    safe_name = safe_name.strip()
    
    # Reject empty names or names starting with a dot (hidden files)
    if not safe_name or safe_name.startswith("."):
        return fallback_name
    
    return safe_name


def build_attachment(attachment: dict[str, Any]) -> dict[str, Any]:
    author = attachment.get("author") or {}
    mime_type = attachment.get("mimeType")
    return {
        "id": attachment.get("id"),
        "filename": attachment.get("filename"),
        "mimeType": mime_type,
        "isImage": is_image_mime(mime_type),
        "size": attachment.get("size"),
        "created": attachment.get("created"),
        "author": author.get("displayName"),
        "content": attachment.get("content"),
        "thumbnail": attachment.get("thumbnail"),
    }


def to_adf_description(text: str) -> dict[str, Any]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return {"type": "doc", "version": 1, "content": []}
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {
                "type": "paragraph",
                "content": [{"type": "text", "text": line}],
            }
            for line in lines
        ],
    }


def build_subtask(issue: dict[str, Any]) -> dict[str, Any]:
    fields = issue.get("fields", {})
    assignee = fields.get("assignee") or {}
    status = fields.get("status") or {}
    priority = fields.get("priority") or {}
    return {
        "key": issue.get("key"),
        "summary": fields.get("summary"),
        "status": status.get("name"),
        "priority": priority.get("name"),
        "assignee": assignee.get("displayName"),
        "issueType": (fields.get("issuetype") or {}).get("name"),
        "url": f"{FIXED_SITE_URL}/browse/{issue.get('key')}",
    }


def get_story_fields() -> str:
    fields = [
        "summary",
        "description",
        "status",
        "assignee",
        "issuetype",
        "priority",
        "sprint",
        "subtasks",
    ]
    if ACCEPTANCE_CRITERIA_FIELD_ID:
        fields.append(ACCEPTANCE_CRITERIA_FIELD_ID)
    return ",".join(fields)


def build_story(issue: dict[str, Any], *, include_subtasks: bool = False) -> dict[str, Any]:
    fields = issue.get("fields", {})
    assignee = fields.get("assignee") or {}
    status = fields.get("status") or {}
    priority = fields.get("priority") or {}
    sprint = fields.get("sprint") or {}
    description = fields.get("description", "")
    if not description or description is None:
        description = ""
    story = {
        "key": issue.get("key"),
        "summary": fields.get("summary"),
        "description": description,
        "acceptanceCriteria": fields.get(ACCEPTANCE_CRITERIA_FIELD_ID),
        "status": status.get("name"),
        "priority": priority.get("name"),
        "assignee": assignee.get("displayName"),
        "issueType": (fields.get("issuetype") or {}).get("name"),
        "sprint": sprint.get("name"),
        "url": f"{FIXED_SITE_URL}/browse/{issue.get('key')}",
    }
    if include_subtasks:
        subtasks = fields.get("subtasks") or []
        story["subtasks"] = [build_subtask(subtask) for subtask in subtasks]
    return story


def get_active_sprint(config: JiraConfig) -> dict[str, Any] | None:
    sprint_payload = jira_get(
        config,
        f"/rest/agile/1.0/board/{FIXED_BOARD_ID}/sprint",
        params={"state": "active"},
        force_fixed_site=True,
    )
    active_sprints = sprint_payload.get("values", [])
    return active_sprints[0] if active_sprints else None


def build_sprint_response(sprint: dict[str, Any], jql: str, stories: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "projectKey": FIXED_PROJECT_KEY,
        "boardId": FIXED_BOARD_ID,
        "acceptanceCriteriaFieldId": ACCEPTANCE_CRITERIA_FIELD_ID,
        "activeSprint": {
            "id": sprint.get("id"),
            "name": sprint.get("name"),
            "state": sprint.get("state"),
            "startDate": sprint.get("startDate"),
            "endDate": sprint.get("endDate"),
            "goal": sprint.get("goal"),
        },
        "jql": jql,
        "count": len(stories),
        "stories": stories,
    }


@mcp.tool(
    name="get_jira_user",
    description="Fetch the authenticated Jira user via /rest/api/3/myself.",
)
def get_jira_user() -> dict[str, Any]:
    """Return authenticated Jira user details from /rest/api/3/myself."""
    config = load_config()
    payload = jira_get(config, "/rest/api/3/myself")

    return {
        "accountId": payload.get("accountId"),
        "displayName": payload.get("displayName"),
        "emailAddress": payload.get("emailAddress"),
        "active": payload.get("active"),
        "timeZone": payload.get("timeZone"),
    }


@mcp.tool(
    name="get_active_sprint_stories",
    description="Fetch Story issues assigned to current user from active sprint on fixed FXDOMAIN board, optionally including subtasks.",
)
def get_active_sprint_stories(include_subtasks: bool = True) -> dict[str, Any]:
    """Return Story issues from the active sprint on the fixed FXDOMAIN board."""
    config = load_config()
    sprint = get_active_sprint(config)
    if sprint is None:
        return {
            "projectKey": FIXED_PROJECT_KEY,
            "boardId": FIXED_BOARD_ID,
            "activeSprint": None,
            "count": 0,
            "stories": [],
        }

    payload = jira_get(
        config,
        f"/rest/agile/1.0/board/{FIXED_BOARD_ID}/sprint/{sprint['id']}/issue",
        params={
            "jql": ACTIVE_SPRINT_STORIES_JQL,
            "fields": get_story_fields(),
            "maxResults": 100,
        },
        force_fixed_site=True,
    )

    stories = [
        build_story(issue, include_subtasks=include_subtasks) for issue in payload.get("issues", [])
    ]
    return build_sprint_response(sprint, ACTIVE_SPRINT_STORIES_JQL, stories)


@mcp.tool(
    name="get_all_current_sprint_stories",
    description="Fetch all Story issues from active sprint on fixed FXDOMAIN board, optionally including subtasks.",
)
def get_all_current_sprint_stories(include_subtasks: bool = True) -> dict[str, Any]:
    """Return all Story issues from the active sprint on the fixed FXDOMAIN board."""
    config = load_config()
    sprint = get_active_sprint(config)
    if sprint is None:
        return {
            "projectKey": FIXED_PROJECT_KEY,
            "boardId": FIXED_BOARD_ID,
            "activeSprint": None,
            "count": 0,
            "stories": [],
        }

    payload = jira_get(
        config,
        f"/rest/agile/1.0/board/{FIXED_BOARD_ID}/sprint/{sprint['id']}/issue",
        params={
            "jql": ALL_CURRENT_SPRINT_STORIES_JQL,
            "fields": get_story_fields(),
            "maxResults": 100,
        },
        force_fixed_site=True,
    )

    stories = [
        build_story(issue, include_subtasks=include_subtasks) for issue in payload.get("issues", [])
    ]
    return build_sprint_response(sprint, ALL_CURRENT_SPRINT_STORIES_JQL, stories)


@mcp.tool(
    name="get_my_assigned_board_stories",
    description="Backward-compatible alias for get_active_sprint_stories.",
)
def get_my_assigned_board_stories(include_subtasks: bool = True) -> dict[str, Any]:
    """Backward-compatible alias for get_active_sprint_stories."""
    return get_active_sprint_stories(include_subtasks=include_subtasks)


@mcp.tool(
    name="create_subtask_for_parent_assignee",
    description="Create a sub-task under a parent issue and assign it to the parent assignee.",
)
def create_subtask_for_parent_assignee(
    parent_issue_key: str,
    summary: str,
    description: str = "",
) -> dict[str, Any]:
    """Create a Jira sub-task under a parent issue and assign it to the parent's assignee."""
    config = load_config()
    
    # Validate input
    parent_key = validate_issue_key(parent_issue_key)
    cleaned_summary = summary.strip()
    if not cleaned_summary:
        raise ValueError("summary cannot be empty.")

    parent_issue = jira_get(
        config,
        f"/rest/api/3/issue/{parent_key}",
        params={"fields": "assignee,project"},
    )
    parent_fields = parent_issue.get("fields") or {}
    parent_assignee = parent_fields.get("assignee") or {}
    parent_project = parent_fields.get("project") or {}
    project_id = parent_project.get("id")
    project_key = parent_project.get("key")
    parent_assignee_account_id = parent_assignee.get("accountId")

    if not project_id or not project_key:
        raise RuntimeError(f"Parent issue {parent_key} does not include project details.")
    if not parent_assignee_account_id:
        raise RuntimeError(
            f"Parent issue {parent_key} is unassigned. Cannot assign sub-task to parent assignee."
        )

    issue_types_payload = jira_get(
        config,
        "/rest/api/3/issuetype/project",
        params={"projectId": project_id},
    )
    subtask_issue_type = next(
        (issue_type for issue_type in issue_types_payload if issue_type.get("subtask") is True),
        None,
    )
    if subtask_issue_type is None:
        raise RuntimeError(f"No sub-task issue type available for project {project_key}.")

    create_payload = {
        "fields": {
            "project": {"id": str(project_id)},
            "parent": {"key": parent_key},
            "summary": cleaned_summary,
            "issuetype": {"id": str(subtask_issue_type["id"])},
            "assignee": {"accountId": parent_assignee_account_id},
        }
    }
    if description:
        create_payload["fields"]["description"] = to_adf_description(description)

    created_issue = jira_post(config, "/rest/api/3/issue", payload=create_payload)
    subtask_key = created_issue.get("key")
    return {
        "parentIssueKey": parent_key,
        "parentAssigneeAccountId": parent_assignee_account_id,
        "projectKey": project_key,
        "createdSubtaskKey": subtask_key,
        "createdIssue": created_issue,
    }


@mcp.tool(
    name="get_issue_attachments",
    description="Fetch attachment metadata (filename, mimeType, size, download URL, thumbnail) for a Jira issue, optionally filtered to images only.",
)
def get_issue_attachments(issue_key: str, images_only: bool = False) -> dict[str, Any]:
    """Return attachment metadata for a Jira issue.

    Set images_only=True to return only image attachments (mimeType starting with "image/"),
    which is useful for pulling screenshots/images from a story.
    """
    config = load_config()
    key = validate_issue_key(issue_key)

    payload = jira_get(
        config,
        f"/rest/api/3/issue/{key}",
        params={"fields": "attachment"},
    )
    fields = payload.get("fields") or {}
    raw_attachments = fields.get("attachment") or []

    attachments = [build_attachment(item) for item in raw_attachments]
    if images_only:
        attachments = [item for item in attachments if item["isImage"]]

    return {
        "issueKey": key,
        "imagesOnly": images_only,
        "count": len(attachments),
        "attachments": attachments,
    }


@mcp.tool(
    name="download_issue_attachments",
    description="Download attachments for a Jira issue to a local directory, optionally limited to images only. Defaults to tmp/{issue_key}/StoryAttachments/ relative to the current working directory.",
)
def download_issue_attachments(
    issue_key: str,
    dest_dir: str | None = None,
    images_only: bool = False,
) -> dict[str, Any]:
    """Download attachments for a Jira issue to dest_dir.

    If dest_dir is not provided, files are saved to
    tmp/{issue_key}/StoryAttachments/ relative to the current working directory
    (wherever the server process is running).

    Set images_only=True to download only image attachments (screenshots/images).
    Returns per-file results with the local path where each file was saved.
    """
    config = load_config()
    key = validate_issue_key(issue_key)

    if dest_dir:
        dest_path = Path(dest_dir).expanduser()
    else:
        dest_path = Path.cwd() / "tmp" / key / "StoryAttachments"
    dest_path.mkdir(parents=True, exist_ok=True)
    dest_path = dest_path.resolve()

    payload = jira_get(
        config,
        f"/rest/api/3/issue/{key}",
        params={"fields": "attachment"},
    )
    fields = payload.get("fields") or {}
    raw_attachments = fields.get("attachment") or []

    results: list[dict[str, Any]] = []
    used_names: set[str] = set()
    for item in raw_attachments:
        mime_type = item.get("mimeType")
        if images_only and not is_image_mime(mime_type):
            continue

        content_url = item.get("content")
        filename = item.get("filename") or f"attachment-{item.get('id')}"
        if not content_url:
            results.append(
                {"filename": filename, "downloaded": False, "error": "No content URL."}
            )
            continue

        # Sanitize filename to prevent path traversal attacks
        safe_name = sanitize_filename(filename, fallback_name=f"attachment-{item.get('id')}")
        unique_name = safe_name
        counter = 1
        while unique_name in used_names or (dest_path / unique_name).exists():
            stem = Path(safe_name).stem
            suffix = Path(safe_name).suffix
            unique_name = f"{stem}_{counter}{suffix}"
            counter += 1
        used_names.add(unique_name)

        target = (dest_path / unique_name).resolve()
        
        # Verify the resolved path is still within dest_path (defense in depth)
        try:
            target.relative_to(dest_path)
        except ValueError:
            results.append(
                {
                    "filename": filename,
                    "downloaded": False,
                    "error": "Path traversal attempt detected",
                }
            )
            continue

        try:
            response = jira_get_binary(config, content_url)
            with target.open("wb") as file_handle:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        file_handle.write(chunk)
            results.append(
                {
                    "filename": filename,
                    "mimeType": mime_type,
                    "isImage": is_image_mime(mime_type),
                    "size": item.get("size"),
                    "downloaded": True,
                    "path": str(target),
                }
            )
        except requests.RequestException as error:
            results.append(
                {"filename": filename, "downloaded": False, "error": "Download failed"}
            )
            logger.error(f"Failed to download {filename}: {error}")

    downloaded_count = sum(1 for result in results if result.get("downloaded"))
    downloaded_paths = [
        result["path"] for result in results if result.get("downloaded")
    ]
    return {
        "issueKey": key,
        "destDir": str(dest_path),
        "imagesOnly": images_only,
        "downloadedCount": downloaded_count,
        "totalConsidered": len(results),
        "downloadedPaths": downloaded_paths,
        "results": results,
    }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
