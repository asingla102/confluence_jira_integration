from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from src.clients.confluence_client import ConfluenceClient
from src.clients.jira_client import JiraClient
from src.config import Settings


class TraceabilityMatrixInput(BaseModel):
    page_title: str = Field(
        default="",
        description="Confluence page title for the matrix; uses env default if empty",
    )


def _coverage_status(partitions: dict[str, list[dict]]) -> tuple[str, str]:
    has_story = bool(partitions["stories"])
    has_test = bool(partitions["tests"])
    if has_story and has_test:
        return "Fully Covered", f"{len(partitions['stories'])} story, {len(partitions['tests'])} test(s)"
    if has_story:
        return "Partial", f"{len(partitions['stories'])} story(ies), no tests yet"
    if has_test:
        return "Partial", f"{len(partitions['tests'])} test(s), no story yet"
    if partitions["epics"]:
        return "Partial", "Epic only — add stories"
    return "Not Covered", "No linked Jira work items"


def create_traceability_tool(settings: Settings) -> BaseTool:
    confluence = ConfluenceClient(settings)
    jira = JiraClient(settings)

    class TraceabilityMatrixTool(BaseTool):
        name: str = "update_traceability_matrix"
        description: str = (
            "Build or refresh a Confluence traceability matrix mapping "
            "REQ-XXX requirements to Jira epics, stories, and test cases."
        )
        args_schema: type[BaseModel] = TraceabilityMatrixInput

        def _run(self, page_title: str = "") -> str:
            title = page_title or settings.traceability_page_title

            requirements: list[dict] = []
            pages = confluence.list_requirement_pages()
            for page in pages:
                html = page.get("body", {}).get("storage", {}).get("value", "")
                requirements.extend(
                    ConfluenceClient.extract_requirements_from_html(html)
                )

            if not requirements:
                space = settings.confluence_space_key
                cql = f'space = "{space}" AND type = page AND text ~ "REQ-"'
                for page in confluence.search_pages(cql, limit=30):
                    html = page.get("body", {}).get("storage", {}).get("value", "")
                    requirements.extend(
                        ConfluenceClient.extract_requirements_from_html(html)
                    )

            jira_map = jira.get_issues_linked_to_requirements()

            seen: set[str] = set()
            rows: list[dict] = []
            for req in requirements:
                req_id = req["id"]
                if req_id in seen:
                    continue
                seen.add(req_id)
                linked = jira_map.get(req_id, [])
                partitions = JiraClient.partition_issues_by_type(linked)
                coverage, notes = _coverage_status(partitions)
                rows.append(
                    {
                        "req_id": req_id,
                        "title": req.get("title", req_id),
                        "epics": partitions["epics"],
                        "stories": partitions["stories"],
                        "tests": partitions["tests"],
                        "coverage": coverage,
                        "notes": notes,
                    }
                )

            for req_id, linked in jira_map.items():
                if req_id not in seen:
                    partitions = JiraClient.partition_issues_by_type(linked)
                    coverage, notes = _coverage_status(partitions)
                    rows.append(
                        {
                            "req_id": req_id,
                            "title": "(requirement not found in Confluence)",
                            "epics": partitions["epics"],
                            "stories": partitions["stories"],
                            "tests": partitions["tests"],
                            "coverage": coverage,
                            "notes": f"Orphan Jira items — {notes}",
                        }
                    )

            if not rows:
                return (
                    "No requirements or Jira items to map. Add REQ-001 IDs in Confluence "
                    "and create epics/stories with matching labels."
                )

            fully = sum(1 for r in rows if r["coverage"] == "Fully Covered")
            partial = sum(1 for r in rows if r["coverage"] == "Partial")
            summary_html = (
                f"<p><strong>Summary:</strong> {fully} fully covered, "
                f"{partial} partial, {len(rows) - fully - partial} not covered "
                f"(of {len(rows)} requirements)</p>"
            )
            table_html = ConfluenceClient.build_traceability_table_html(rows)
            body = summary_html + table_html

            existing = confluence.get_page_by_title(title)
            if existing:
                page_id = existing["id"]
                version = existing["version"]["number"]
                result = confluence.update_page(page_id, title, body, version)
            else:
                result = confluence.create_page(title, body)

            link = f"{settings.confluence_url}{result['_links']['webui']}"
            return (
                f"Traceability matrix updated: {link}\n"
                f"Fully covered: {fully}/{len(rows)} requirements"
            )

    return TraceabilityMatrixTool()
