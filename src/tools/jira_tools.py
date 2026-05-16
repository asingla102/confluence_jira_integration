from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from src.clients.jira_client import JiraClient
from src.config import Settings


class JiraCreateEpicInput(BaseModel):
    summary: str = Field(..., description="Epic title (usually matches the requirements doc name)")
    description: str = Field(..., description="Epic scope and goals")
    confluence_page_url: str = Field(
        default="",
        description="URL of the Confluence requirements document",
    )


class JiraCreateStoryInput(BaseModel):
    summary: str = Field(..., description="Story title for one requirement")
    description: str = Field(
        ...,
        description="User story, acceptance criteria, and implementation notes",
    )
    epic_key: str = Field(..., description="Parent epic issue key (e.g. PROJ-1)")
    requirement_ids: list[str] = Field(
        default_factory=list,
        description="REQ-XXX ids this story implements (e.g. ['REQ-001'])",
    )


class JiraCreateTestInput(BaseModel):
    summary: str = Field(..., description="Short test case title")
    description: str = Field(..., description="Test steps, expected results, preconditions")
    requirement_ids: list[str] = Field(
        default_factory=list,
        description="REQ-XXX ids this test validates",
    )
    epic_key: str = Field(
        default="",
        description="Optional epic key to link the test under the same epic",
    )


class JiraListIssuesInput(BaseModel):
    requirement_id: str = Field(
        default="",
        description="Optional REQ-XXX filter; leave empty for recent project issues",
    )
    issue_category: str = Field(
        default="all",
        description="Filter: all, story, epic, or test",
    )


def create_jira_tools(settings: Settings) -> list[BaseTool]:
    client = JiraClient(settings)

    class JiraCreateEpicTool(BaseTool):
        name: str = "jira_create_epic"
        description: str = (
            "Create a Jira Epic for a Confluence requirements document. "
            "Call once per document before creating stories."
        )
        args_schema: type[BaseModel] = JiraCreateEpicInput

        def _run(
            self,
            summary: str,
            description: str,
            confluence_page_url: str = "",
        ) -> str:
            result = client.create_epic(
                summary=summary,
                description=description,
                confluence_page_url=confluence_page_url or None,
            )
            key = result["key"]
            url = f"{settings.site_url}/browse/{key}"
            return f"Created Jira Epic {key}: {url}"

    class JiraCreateStoryTool(BaseTool):
        name: str = "jira_create_story"
        description: str = (
            "Create a Jira Story under an epic for one REQ-XXX requirement. "
            "Labels are set from requirement_ids for traceability."
        )
        args_schema: type[BaseModel] = JiraCreateStoryInput

        def _run(
            self,
            summary: str,
            description: str,
            epic_key: str,
            requirement_ids: list[str] | None = None,
        ) -> str:
            result = client.create_story(
                summary=summary,
                description=description,
                epic_key=epic_key,
                requirement_ids=requirement_ids or [],
            )
            key = result["key"]
            url = f"{settings.site_url}/browse/{key}"
            reqs = ", ".join(requirement_ids or []) or "none"
            return f"Created Jira Story {key} under {epic_key} (REQ: {reqs}): {url}"

    class JiraCreateTestTool(BaseTool):
        name: str = "jira_create_test_case"
        description: str = (
            "Create a Jira test case linked to requirement IDs via labels."
        )
        args_schema: type[BaseModel] = JiraCreateTestInput

        def _run(
            self,
            summary: str,
            description: str,
            requirement_ids: list[str] | None = None,
            epic_key: str = "",
        ) -> str:
            result = client.create_test_case(
                summary=summary,
                description=description,
                requirement_ids=requirement_ids or [],
                epic_key=epic_key or None,
            )
            key = result["key"]
            url = f"{settings.site_url}/browse/{key}"
            reqs = ", ".join(requirement_ids or []) or "none"
            return f"Created Jira test case {key} (traces to: {reqs}): {url}"

    class JiraListIssuesTool(BaseTool):
        name: str = "jira_list_issues"
        description: str = (
            "List Jira epics, stories, or test cases, optionally filtered by REQ-XXX label."
        )
        args_schema: type[BaseModel] = JiraListIssuesInput

        def _run(
            self,
            requirement_id: str = "",
            issue_category: str = "all",
        ) -> str:
            project = client.settings.jira_project_key
            parts = [f'project = "{project}"']
            if requirement_id:
                parts.append(f'labels = "{requirement_id.upper()}"')
            if issue_category == "epic":
                parts.append(f'type = "{client.settings.jira_epic_issue_type}"')
            elif issue_category == "story":
                parts.append(f'type = "{client.settings.jira_story_issue_type}"')
            elif issue_category == "test":
                parts.append(f'type = "{client.settings.jira_test_issue_type}"')
            jql = " AND ".join(parts) + " ORDER BY created DESC"

            issues = client.search_issues(jql=jql, max_results=50)
            if not issues:
                return "No issues found."

            lines = [f"Found {len(issues)} issue(s):"]
            for issue in issues:
                key = issue["key"]
                fields = issue.get("fields", {})
                summary = fields.get("summary", "")
                itype = fields.get("issuetype", {}).get("name", "")
                labels = fields.get("labels", [])
                lines.append(
                    f"- {key} [{itype}]: {summary} [labels: {', '.join(labels)}]"
                )
            return "\n".join(lines)

    return [
        JiraCreateEpicTool(),
        JiraCreateStoryTool(),
        JiraCreateTestTool(),
        JiraListIssuesTool(),
    ]
