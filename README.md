# Jira MCP

Small Python MCP server for Jira Cloud.

## Prerequisite

- Python 3.10+ (the `mcp` package does not install on Python 3.9)

## Tool

- `get_jira_user`: fetches the authenticated Jira user via `/rest/api/3/myself`
- `get_current_active_sprint_info`: fetches the active sprint metadata from the configured project board (set via `JIRA_PROJECT_KEY` and `JIRA_BOARD_ID`)
- `get_active_sprint_stories`: fetches Story issues assigned to the current user from the active sprint on the configured board, excluding `Ready for Production` (includes subtasks by default)
- `get_my_assigned_board_stories`: backward-compatible alias of `get_active_sprint_stories`
- `get_all_current_sprint_stories`: fetches all Story issues from the active sprint on the configured board, excluding `Ready for Production` (includes subtasks by default)
- `move_story_to_in_progress`: transitions a Story from `Ready for Work` to `In Progress` with validation checks
- `create_subtask_for_parent_assignee`: creates a sub-task under a parent issue and assigns it to the same assignee as the parent issue
- `get_issue_attachments`: fetches attachment metadata (filename, mimeType, size, download URL, thumbnail) for a Jira issue; set `images_only=true` to return only screenshots/images
- `download_issue_attachments`: downloads an issue's attachments to a local directory (defaults to `tmp/{issue_key}/StoryAttachments/` relative to the current working directory); set `images_only=true` to download only images

## Environment

Set these variables before starting the server:

- `ATLASSIAN_SITE_URL` or `JIRA_SITE_URL`
- `ATLASSIAN_EMAIL` or `JIRA_EMAIL_ID`
- `ATLASSIAN_API_TOKEN` or `JIRA_API_KEY`

Example:

```bash
source ~/.zshrc
export ATLASSIAN_API_TOKEN="$JIRA_API_KEY"
export ATLASSIAN_EMAIL="$JIRA_EMAIL_ID"
export ATLASSIAN_SITE_URL="https://your-company.atlassian.net"
export JIRA_PROJECT_KEY="YOUR_PROJECT_KEY"
export JIRA_BOARD_ID="12345"
```

## Run

From the project directory:

```bash
./run.sh
```

If your Mac only has Python 3.9, install a newer one first:

```bash
brew install python@3.11
```

Or:

```bash
python3 -m jira_mcp.server
```
