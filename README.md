# Azure DevOps Server MCP

A Model Context Protocol (MCP) server for Azure DevOps **Server** (TFS). If you are looking for the Azure DevOps Services Cloud version, please see the official [azure-devops-mcp](https://github.com/microsoft/azure-devops-mcp) from Microsoft.

## Features

- **Git Repositories**: List repositories, browse files, get commit history, and manage branches
- **Pull Requests**: Create, read, update PRs, manage comments and reviews
- **Team Projects**: List projects, get project details, and manage teams
- **Work Items**: Create, read, update, and query work items with full field support
- **WIQL Support**: Execute custom Work Item Query Language queries

## Prerequisites


### Python 3.10+

Ensure you have Python 3.10+ installed:

```bash
python --version
python3 --version
```

### Using uvx (Recommended)

Install [uv](https://github.com/astral-sh/uv) for fast Python package management:

```bash
# macOS/Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

## Configuration

### Personal Access Token

To interact with Azure DevOps Server, you need a Personal Access Token (PAT). **Make sure to only use this PAT with the MCP server and no other applications.**

1. Go to your Azure DevOps Server web interface
2. Click on user top right corner -> Security → Personal Access Tokens
3. Create a new token with the following scopes:
   - **Work Items**: Read & Write
   - **Project and Team**: Read
   - **Code**: Read & Write (for Git repositories and Pull Requests)

### MCP Configuration

If you want to avoid putting sensitive information like the token in the config file, you can set them as environment:

**Linux / macOS:**

You can add the following variables to your shell profile (e.g., `~/.bashrc`, `~/.zshrc`) to not have them in the config file:

```bash
export AZURE_DEVOPS_SERVER_URL="https://your-server.company.com/tfs"
export AZURE_DEVOPS_SERVER_TOKEN="your-personal-access-token"
export AZURE_DEVOPS_SERVER_API_VERSION="7.1-preview.3"
export AZURE_DEVOPS_SERVER_COLLECTION="collection-name"
```

**Windows:**

You can add the following variables to your system environment or user environment to not have them in the config file:

```bash
setx AZURE_DEVOPS_SERVER_URL "https://your-server.company.com/tfs"
setx AZURE_DEVOPS_SERVER_TOKEN "your-personal-access-token"
setx AZURE_DEVOPS_SERVER_API_VERSION "7.1-preview.3"
setx AZURE_DEVOPS_SERVER_COLLECTION "collection-name"
```

After setting environment variables, you can use them in the MCP config like this:

```json
{
  "mcpServers": {
    "azure-devops-server": {
      "command": "uvx",
      "args": [
        "git+https://github.com/Ravio1i/azure-devops-server-mcp.git"
      ],
    }
  }
}
```
see https://code.visualstudio.com/docs/copilot/customization/mcp-servers
For GitHub Copilot it uses `servers` instead of `mcpServers`:

```json
{
  "servers": {
    "azure-devops-server": {
      "command": "uvx",
      "args": [
        "git+https://github.com/Ravio1i/azure-devops-server-mcp.git"
      ]
    }
  }
}
```
See the documentation for details: [Add an MCP server to your user configuration](https://code.visualstudio.com/docs/copilot/customization/mcp-servers#_add-an-mcp-server-to-your-user-configuration)

### GitHub Copilot License

You need a valid GitHub Copilot or another Copilot license to use this integration.

## Usage

Once configured, you can use natural language to interact with your Azure DevOps Server:

### Git Repositories

- "List all repositories in project 'MyProject'"
- "Show me branches in repository 'MyRepo'"
- "Get the latest 10 commits from main branch in 'MyRepo'"
- "Show me the content of 'README.md' file from 'MyRepo'"
- "List files in the 'src' folder of 'MyRepo'"

### Pull Requests

- "List active pull requests in repository 'MyRepo'"
- "Create a PR from 'feature-branch' to 'main' with title 'Add new feature'"
- "Show me details of pull request #42 in 'MyRepo'"
- "Get comments on pull request #42"
- "Update PR #42 status to completed"

### Team Projects

- "List all team projects"
- "Get details for project 'MyProject'"
- "Show me teams in the 'Development' project"

### Work Items

- "List recent work items from project 'MyProject'"
- "Create a bug titled 'Login issue' in project 'WebApp'"
- "Update work item 1234 to set state to 'In Progress'"
- "Query all tasks assigned to john.doe@company.com in project 'MyProject'"


### Advanced Queries

- "Find all high priority bugs in 'MyProject' that are active"
- "Show me work items changed in the last week"

## Available Tools

### Git Repository Tools

- `list_repositories(project)`: Get all repositories in a project
- `get_repository(project, repository_id)`: Get specific repository details
- `list_branches(project, repository_id, limit?)`: List branches in repository
- `get_commits(project, repository_id, branch?, limit?)`: Get commit history
- `get_file_content(project, repository_id, path, branch?)`: Get file content
- `list_repository_items(project, repository_id, path?, branch?, limit?)`: List files/folders

### Pull Request Tools

- `list_pull_requests(project, repository_id, status?, limit?)`: List pull requests
- `get_pull_request(project, repository_id, pull_request_id)`: Get PR details
- `get_pull_request_commits(project, repository_id, pull_request_id, limit?, page_size?, continuation_token?)`: Read commit history for a PR with optional continuation pagination
- `get_pull_request_iterations(project, repository_id, pull_request_id)`: Read source, target, and common commit IDs for each PR iteration
- `create_pull_request(project, repository_id, title, description, source_branch, target_branch, reviewers?)`: Create new PR
- `get_pull_request_comments(project, repository_id, pull_request_id, limit?)`: Get PR comments
- `update_pull_request(project, repository_id, pull_request_id, ...)`: Update PR

PR commit reads keep the first-page list response and commit item shape when
pagination is not requested. Set `page_size` to receive `commits`,
`continuation_token`, and `has_more`, then pass the token to continue. Continuation
uses the pull request ID and repository, not the source branch ref, so it remains
independent of whether that branch still exists. Inline comment anchors include every
available start/end line and column, plus iteration comparison and tracking context.

### Test Plan Tools

- `get_test_suites_and_points(project, plan_id, outcome?)`: Read all suites and test points, optionally filtered by outcome

When `outcome` is omitted, the result includes every outcome returned by Azure DevOps,
including `NotApplicable`. Point and suite continuation pages are collected before a
total is returned; failures are surfaced rather than represented as a successful
partial total. The result includes page counts and totals. Recursive point retrieval
is requested for each root suite.

### Team Project Tools

- `list_team_projects()`: Get all projects in the collection
- `get_team_project(project_id_or_name)`: Get specific project details
- `list_teams(project_id_or_name)`: List teams in a project

### Work Item Tools

- `list_work_items(project, query?, limit?, fields?)`: List work items with optional WIQL query and field projection
- `get_work_items_by_ids(work_item_ids, fields?)`: Read up to 200 explicit work item IDs
- `get_work_item(work_item_id)`: Get specific work item details
- `get_work_item_comments(project, work_item_id, limit?, order?, page_size?, continuation_token?, include_rendered?)`: Read work item comments; ordering, paging, and rendered fields are opt-in
- `create_work_item(project, work_item_type, title, ...)`: Create new work item
- `update_work_item(work_item_id, ...)`: Update existing work item
- `query_work_items(project, filters...)`: Query with field filters

Field projection is opt-in and returns requested values under `fields`, while the
legacy summary fields remain unchanged. List results follow the WIQL result order;
requested fields missing from an item are omitted from its `fields` object.
Identity-reference values are normalized to
`display_name`, `unique_name`, and `id`; identity URLs and other metadata are omitted.
`get_work_items_by_ids` preserves input order and reports unavailable IDs in
`missing_ids` with `complete: false`; API failures are raised instead of returning a
success-shaped partial result.

`get_work_item_comments` preserves the default list response and leaves ordering to
the service when `order` is omitted. `order` accepts `asc`/`ascending` or
`desc`/`descending`. Set `page_size` to opt into page objects containing
`comments`, an opaque `continuation_token` (or `null` when complete), and `has_more`.
Pass the returned token to retrieve the next page. Pages are capped at 200 comments.

`include_rendered=true` adds normalized comment format, a sanitized `rendered_html`
value containing only basic formatting tags, and mention type/count summaries. The
HTML contains no attributes, links, scripts, or embedded content; mention summaries
do not include identity values. These fields do not expose modified-by details.
Tests use deterministic fixtures/mocks only; they do not establish compatibility
with a particular Azure DevOps Server version or prove that its live comments endpoint
returns every optional field.

## Development Setup

Clone the repository

```bash
git clone https://github.com/Ravio1i/azure-devops-server-mcp
echo $PWD
```

Use `uv` to run the MCP server directly from the cloned directory:

- Edit your environment variables in `env`
- Adjust the path in the `args` section to point to your cloned repository

```json
{
  "mcpServers": {
    "azure-devops-server": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/azure-devops-server-mcp",
        "run", 
        "azure-devops-server-mcp"
      ],
      "env": {
        "AZURE_DEVOPS_SERVER_URL": "https://your-server.company.com/tfs",
        "AZURE_DEVOPS_SERVER_TOKEN": "your-personal-access-token",
        "AZURE_DEVOPS_SERVER_API_VERSION": "7.1-preview.3",
        "AZURE_DEVOPS_SERVER_COLLECTION": "collection-name"
      }
    }
  }
}
```
