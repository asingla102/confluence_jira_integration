"""Direct API pipeline (no LLM) for Confluence → Jira → traceability matrix."""

from dataclasses import dataclass

from src.clients.confluence_client import ConfluenceClient
from src.clients.jira_client import JiraClient
from src.config import Settings
from src.tools.traceability_tools import create_traceability_tool


@dataclass
class Requirement:
    req_id: str
    title: str
    description: str
    acceptance_criteria: list[str]


DEFAULT_REQUIREMENTS: list[Requirement] = [
    Requirement(
        req_id="REQ-001",
        title="Valid login",
        description="User can log in with valid email and password.",
        acceptance_criteria=[
            "Given valid credentials, user reaches the dashboard",
            "Session token is created",
        ],
    ),
    Requirement(
        req_id="REQ-002",
        title="Invalid credentials error",
        description="Invalid credentials show a clear error message.",
        acceptance_criteria=[
            "Error message is shown without revealing which field failed",
            "User remains on the login page",
        ],
    ),
    Requirement(
        req_id="REQ-003",
        title="Account lockout",
        description="Account locks after 5 failed login attempts.",
        acceptance_criteria=[
            "After 5 failures, account is locked for 15 minutes",
            "User sees lockout message with support contact",
        ],
    ),
]


def _build_confluence_markdown(doc_title: str, requirements: list[Requirement]) -> str:
    lines = [f"# {doc_title}", "", "Requirements specification for user login.", ""]
    for req in requirements:
        lines.append(f"## {req.req_id}: {req.title}")
        lines.append("")
        lines.append(req.description)
        lines.append("")
        lines.append("**Acceptance criteria:**")
        for ac in req.acceptance_criteria:
            lines.append(f"- {ac}")
        lines.append("")
    return "\n".join(lines)


def run_pipeline(
    settings: Settings,
    doc_title: str = "User Login Requirements",
    requirements: list[Requirement] | None = None,
    create_tests: bool = True,
) -> dict:
    reqs = requirements or DEFAULT_REQUIREMENTS
    confluence = ConfluenceClient(settings)
    jira = JiraClient(settings)

    markdown = _build_confluence_markdown(doc_title, reqs)
    html = ConfluenceClient.markdown_to_storage_html(markdown)

    existing = confluence.get_page_by_title(doc_title)
    if existing:
        page = confluence.update_page(
            existing["id"], doc_title, html, existing["version"]["number"]
        )
        action = "Updated"
    else:
        page = confluence.create_page(doc_title, html)
        action = "Created"

    page_url = f"{settings.confluence_url}{page['_links']['webui']}"
    print(f"{action} Confluence page: {page_url}")

    epic = jira.create_epic(
        summary=doc_title,
        description=f"Epic for {doc_title} requirements document.",
        confluence_page_url=page_url,
    )
    epic_key = epic["key"]
    epic_url = f"{settings.site_url}/browse/{epic_key}"
    print(f"Created Epic {epic_key}: {epic_url}")

    story_keys: list[str] = []
    for req in reqs:
        story_desc = (
            f"{req.description}\n\n"
            f"**Acceptance criteria:**\n"
            + "\n".join(f"- {ac}" for ac in req.acceptance_criteria)
        )
        story = jira.create_story(
            summary=f"{req.req_id}: {req.title}",
            description=story_desc,
            epic_key=epic_key,
            requirement_ids=[req.req_id],
        )
        story_keys.append(story["key"])
        print(f"  Story {story['key']} <- {req.req_id}")

    test_keys: list[str] = []
    if create_tests:
        for req in reqs:
            test_desc = (
                f"**Requirement:** {req.req_id} — {req.title}\n\n"
                f"**Preconditions:** User on login page\n\n"
                f"**Steps:**\n"
                f"1. Execute scenario for {req.req_id}\n\n"
                f"**Expected:** " + "; ".join(req.acceptance_criteria)
            )
            try:
                test = jira.create_test_case(
                    summary=f"Test {req.req_id}: {req.title}",
                    description=test_desc,
                    requirement_ids=[req.req_id],
                    epic_key=epic_key,
                )
                test_keys.append(test["key"])
                print(f"  Test {test['key']} <- {req.req_id}")
            except Exception as exc:
                print(f"  Skipped test for {req.req_id}: {exc}")

    matrix_tool = create_traceability_tool(settings)
    matrix_result = matrix_tool._run()
    print(matrix_result)

    return {
        "confluence_url": page_url,
        "epic_key": epic_key,
        "story_keys": story_keys,
        "test_keys": test_keys,
        "matrix": matrix_result,
    }
