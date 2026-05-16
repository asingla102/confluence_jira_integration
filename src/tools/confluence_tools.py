from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from src.clients.confluence_client import ConfluenceClient
from src.config import Settings


class ConfluenceWriteInput(BaseModel):
    title: str = Field(..., description="Page title in Confluence")
    content_markdown: str = Field(
        ...,
        description="Page body in markdown. Include REQ-001 style IDs for traceability.",
    )


class ConfluenceReadRequirementsInput(BaseModel):
    label: str = Field(
        default="requirement",
        description="Confluence label used to find requirement pages",
    )


def create_confluence_tools(settings: Settings) -> list[BaseTool]:
    client = ConfluenceClient(settings)

    class ConfluenceWriteTool(BaseTool):
        name: str = "confluence_write_page"
        description: str = (
            "Create or update a Confluence documentation page. "
            "Use REQ-XXX identifiers in headings for requirements traceability."
        )
        args_schema: type[BaseModel] = ConfluenceWriteInput

        def _run(self, title: str, content_markdown: str) -> str:
            html = ConfluenceClient.markdown_to_storage_html(content_markdown)
            existing = client.get_page_by_title(title)
            if existing:
                page_id = existing["id"]
                version = existing["version"]["number"]
                result = client.update_page(page_id, title, html, version)
                link = f"{settings.confluence_url}{result['_links']['webui']}"
                return f"Updated Confluence page '{title}': {link}"

            result = client.create_page(title, html)
            link = f"{settings.confluence_url}{result['_links']['webui']}"
            return f"Created Confluence page '{title}': {link}"

    class ConfluenceReadRequirementsTool(BaseTool):
        name: str = "confluence_read_requirements"
        description: str = (
            "List requirements from Confluence pages labeled 'requirement' "
            "or containing REQ-XXX identifiers."
        )
        args_schema: type[BaseModel] = ConfluenceReadRequirementsInput

        def _run(self, label: str = "requirement") -> str:
            pages = client.list_requirement_pages(label=label)
            all_reqs: list[dict] = []

            for page in pages:
                html = page.get("body", {}).get("storage", {}).get("value", "")
                reqs = ConfluenceClient.extract_requirements_from_html(html)
                for r in reqs:
                    r["page_title"] = page.get("title", "")
                all_reqs.extend(reqs)

            if not all_reqs:
                space = client.settings.confluence_space_key
                cql = f'space = "{space}" AND type = page AND text ~ "REQ-"'
                pages = client.search_pages(cql, limit=30)
                for page in pages:
                    html = page.get("body", {}).get("storage", {}).get("value", "")
                    reqs = ConfluenceClient.extract_requirements_from_html(html)
                    for r in reqs:
                        r["page_title"] = page.get("title", "")
                    all_reqs.extend(reqs)

            if not all_reqs:
                return (
                    "No requirements found. Tag pages with label 'requirement' "
                    "or use REQ-001 IDs."
                )

            lines = [f"Found {len(all_reqs)} requirement(s):"]
            for r in all_reqs:
                lines.append(
                    f"- {r['id']}: {r['title']} (page: {r.get('page_title', 'n/a')})"
                )
            return "\n".join(lines)

    return [ConfluenceWriteTool(), ConfluenceReadRequirementsTool()]
