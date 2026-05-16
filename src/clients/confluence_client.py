import re
from html import escape

import requests
from requests.auth import HTTPBasicAuth

from src.config import Settings

REQ_ID_PATTERN = re.compile(r"\b(REQ-\d{3,})\b", re.IGNORECASE)


class ConfluenceClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.base = f"{settings.confluence_url}/rest/api"
        self.auth = HTTPBasicAuth(settings.email, settings.api_token)

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        url = f"{self.base}{path}"
        resp = requests.request(method, url, auth=self.auth, timeout=60, **kwargs)
        resp.raise_for_status()
        return resp

    def create_page(
        self,
        title: str,
        body_html: str,
        parent_id: str | None = None,
        space_key: str | None = None,
    ) -> dict:
        space = space_key or self.settings.confluence_space_key
        payload: dict = {
            "type": "page",
            "title": title,
            "space": {"key": space},
            "body": {
                "storage": {
                    "value": body_html,
                    "representation": "storage",
                }
            },
        }
        if parent_id:
            payload["ancestors"] = [{"id": parent_id}]
        elif self.settings.confluence_parent_page_id:
            payload["ancestors"] = [{"id": self.settings.confluence_parent_page_id}]

        return self._request("POST", "/content", json=payload).json()

    def update_page(self, page_id: str, title: str, body_html: str, version: int) -> dict:
        payload = {
            "id": page_id,
            "type": "page",
            "title": title,
            "version": {"number": version + 1},
            "body": {
                "storage": {
                    "value": body_html,
                    "representation": "storage",
                }
            },
        }
        return self._request("PUT", f"/content/{page_id}", json=payload).json()

    def get_page_by_title(self, title: str, space_key: str | None = None) -> dict | None:
        space = space_key or self.settings.confluence_space_key
        params = {"title": title, "spaceKey": space, "expand": "body.storage,version"}
        data = self._request("GET", "/content", params=params).json()
        results = data.get("results", [])
        return results[0] if results else None

    def get_page(self, page_id: str) -> dict:
        params = {"expand": "body.storage,version,space"}
        return self._request("GET", f"/content/{page_id}", params=params).json()

    def search_pages(self, cql: str, limit: int = 25) -> list[dict]:
        params = {"cql": cql, "limit": limit, "expand": "body.storage"}
        data = self._request("GET", "/content/search", params=params).json()
        return data.get("results", [])

    def list_requirement_pages(self, label: str = "requirement") -> list[dict]:
        space = self.settings.confluence_space_key
        cql = f'space = "{space}" AND type = page AND label = "{label}"'
        return self.search_pages(cql, limit=50)

    @staticmethod
    def extract_requirements_from_html(html: str) -> list[dict]:
        """Parse REQ-XXX ids and nearby headings from Confluence storage HTML."""
        requirements: list[dict] = []
        seen: set[str] = set()

        for match in REQ_ID_PATTERN.finditer(html):
            req_id = match.group(1).upper()
            if req_id in seen:
                continue
            seen.add(req_id)

            start = max(0, match.start() - 200)
            snippet = html[start : match.end() + 300]
            title_match = re.search(r"<h[1-6][^>]*>([^<]+)</h[1-6]>", snippet)
            title = title_match.group(1).strip() if title_match else req_id

            plain = re.sub(r"<[^>]+>", " ", snippet)
            plain = re.sub(r"\s+", " ", plain).strip()[:400]

            requirements.append(
                {"id": req_id, "title": title, "description": plain}
            )

        return requirements

    @staticmethod
    def _issue_links(issues: list[dict]) -> str:
        if not issues:
            return "<em>None</em>"
        return ", ".join(
            f'<a href="{escape(i["url"])}">{escape(i["key"])}</a>'
            for i in issues
        )

    @staticmethod
    def build_traceability_table_html(rows: list[dict]) -> str:
        header = """
        <h1>Requirements Traceability Matrix</h1>
        <p>Links Confluence requirements to Jira epics/stories and test cases.</p>
        <table data-layout="default">
        <tbody>
        <tr>
          <th><p><strong>Requirement ID</strong></p></th>
          <th><p><strong>Requirement</strong></p></th>
          <th><p><strong>Epic</strong></p></th>
          <th><p><strong>Story(ies)</strong></p></th>
          <th><p><strong>Test Case(s)</strong></p></th>
          <th><p><strong>Coverage</strong></p></th>
          <th><p><strong>Notes</strong></p></th>
        </tr>
        """
        body_rows = []
        for row in rows:
            coverage = row.get("coverage", "Not Covered")
            if coverage == "Fully Covered":
                color = "#006644"
            elif coverage == "Partial":
                color = "#FF8B00"
            else:
                color = "#FF5630"
            body_rows.append(
                f"<tr>"
                f"<td><p>{escape(row['req_id'])}</p></td>"
                f"<td><p>{escape(row['title'])}</p></td>"
                f"<td><p>{ConfluenceClient._issue_links(row.get('epics', []))}</p></td>"
                f"<td><p>{ConfluenceClient._issue_links(row.get('stories', []))}</p></td>"
                f"<td><p>{ConfluenceClient._issue_links(row.get('tests', []))}</p></td>"
                f"<td><p><span style=\"color:{color}\"><strong>{escape(coverage)}</strong></span></p></td>"
                f"<td><p>{escape(row.get('notes', ''))}</p></td>"
                f"</tr>"
            )
        footer = "</tbody></table>"
        return header + "".join(body_rows) + footer

    @staticmethod
    def markdown_to_storage_html(markdown_text: str) -> str:
        """Minimal markdown → Confluence storage HTML."""
        lines = markdown_text.strip().split("\n")
        parts: list[str] = []
        in_list = False

        for line in lines:
            stripped = line.strip()
            if not stripped:
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                continue

            if stripped.startswith("### "):
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                parts.append(f"<h3>{escape(stripped[4:])}</h3>")
            elif stripped.startswith("## "):
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                parts.append(f"<h2>{escape(stripped[3:])}</h2>")
            elif stripped.startswith("# "):
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                parts.append(f"<h1>{escape(stripped[2:])}</h1>")
            elif stripped.startswith("- ") or stripped.startswith("* "):
                if not in_list:
                    parts.append("<ul>")
                    in_list = True
                parts.append(f"<li><p>{escape(stripped[2:])}</p></li>")
            else:
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                parts.append(f"<p>{escape(stripped)}</p>")

        if in_list:
            parts.append("</ul>")
        return "".join(parts)
