import re

import requests
from requests.auth import HTTPBasicAuth

from src.config import Settings

REQ_ID_PATTERN = re.compile(r"\b(REQ-\d{3,})\b", re.IGNORECASE)


class JiraClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.base = f"{settings.jira_url}/rest/api/3"
        self.auth = HTTPBasicAuth(settings.email, settings.api_token)

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        url = f"{self.base}{path}"
        resp = requests.request(method, url, auth=self.auth, timeout=60, **kwargs)
        if not resp.ok:
            detail = resp.text[:500]
            raise requests.HTTPError(
                f"{resp.status_code} {resp.reason}: {detail}", response=resp
            )
        return resp

    def _project_key(self) -> str:
        project = self.settings.jira_project_key
        if not project:
            raise ValueError("Set JIRA_PROJECT_KEY in .env")
        return project

    def create_issue(
        self,
        issue_type: str,
        summary: str,
        description: str,
        requirement_ids: list[str] | None = None,
        labels: list[str] | None = None,
        epic_key: str | None = None,
        extra_labels: list[str] | None = None,
    ) -> dict:
        req_labels = [rid.upper() for rid in (requirement_ids or [])]
        all_labels = list(labels or []) + list(extra_labels or []) + req_labels

        desc_text = description
        if requirement_ids:
            refs = ", ".join(requirement_ids)
            desc_text = f"{description}\n\n*Traces to:* {refs}"

        fields: dict = {
            "project": {"key": self._project_key()},
            "summary": summary,
            "issuetype": {"name": issue_type},
            "description": self._adf_description(desc_text),
            "labels": all_labels,
        }

        if epic_key and issue_type.lower() != "epic":
            self._apply_epic_link(fields, epic_key)

        payload = {"fields": fields}
        return self._request("POST", "/issue", json=payload).json()

    def _apply_epic_link(self, fields: dict, epic_key: str) -> None:
        """Link child issues to an epic.

        Team-managed: uses ``parent`` (epic issue as parent).
        Company-managed: uses ``JIRA_EPIC_LINK_FIELD`` when set.
        """
        if self.settings.jira_project_style == "team-managed":
            fields["parent"] = {"key": epic_key}
        elif self.settings.jira_epic_link_field:
            fields[self.settings.jira_epic_link_field] = epic_key
        else:
            fields["parent"] = {"key": epic_key}

    def create_epic(
        self,
        summary: str,
        description: str,
        confluence_page_url: str | None = None,
        labels: list[str] | None = None,
    ) -> dict:
        desc = description
        if confluence_page_url:
            desc = f"{description}\n\n*Requirements document:* {confluence_page_url}"
        epic_labels = list(labels or []) + ["requirements-epic"]
        return self.create_issue(
            issue_type=self.settings.jira_epic_issue_type,
            summary=summary,
            description=desc,
            labels=epic_labels,
            extra_labels=["confluence-sync"],
        )

    def create_story(
        self,
        summary: str,
        description: str,
        epic_key: str,
        requirement_ids: list[str] | None = None,
        labels: list[str] | None = None,
    ) -> dict:
        return self.create_issue(
            issue_type=self.settings.jira_story_issue_type,
            summary=summary,
            description=description,
            requirement_ids=requirement_ids,
            labels=labels,
            epic_key=epic_key,
            extra_labels=["confluence-sync"],
        )

    def create_test_case(
        self,
        summary: str,
        description: str,
        requirement_ids: list[str] | None = None,
        labels: list[str] | None = None,
        epic_key: str | None = None,
    ) -> dict:
        return self.create_issue(
            issue_type=self.settings.jira_test_issue_type,
            summary=summary,
            description=description,
            requirement_ids=requirement_ids,
            labels=labels,
            epic_key=epic_key,
            extra_labels=["automated-test"],
        )

    def search_issues(self, jql: str | None = None, max_results: int = 100) -> list[dict]:
        project = self._project_key()
        query = jql or f'project = "{project}" ORDER BY created DESC'
        params = {
            "jql": query,
            "maxResults": max_results,
            "fields": "summary,description,labels,status,issuetype,parent",
        }
        data = self._request("GET", "/search/jql", params=params).json()
        return data.get("issues", [])

    def get_issues_linked_to_requirements(self) -> dict[str, list[dict]]:
        """Map REQ-XXX to Jira issues and their parent epics."""
        project = self._project_key()
        jql = f'project = "{project}" AND labels IS NOT EMPTY ORDER BY created DESC'
        issues = self.search_issues(jql=jql, max_results=200)
        mapping: dict[str, list[dict]] = {}

        for issue in issues:
            key = issue["key"]
            fields = issue.get("fields", {})
            summary = fields.get("summary", "")
            labels = [lb.upper() for lb in fields.get("labels", [])]
            desc = self._plain_from_adf(fields.get("description"))
            issue_type = fields.get("issuetype", {}).get("name", "")

            req_ids: set[str] = set()
            for label in labels:
                if REQ_ID_PATTERN.fullmatch(label):
                    req_ids.add(label)
            for match in REQ_ID_PATTERN.finditer(desc + " " + summary):
                req_ids.add(match.group(1).upper())

            issue_info = {
                "key": key,
                "summary": summary,
                "url": f"{self.settings.site_url}/browse/{key}",
                "status": fields.get("status", {}).get("name", ""),
                "issue_type": issue_type,
            }
            for req_id in req_ids:
                linked = mapping.setdefault(req_id, [])
                linked.append(issue_info)

                parent_info = self._parent_issue_info(fields.get("parent"))
                if parent_info and not any(
                    item["key"] == parent_info["key"] for item in linked
                ):
                    linked.append(parent_info)

        return mapping

    def _parent_issue_info(self, parent: dict | None) -> dict | None:
        if not parent or not parent.get("key"):
            return None

        parent_fields = parent.get("fields", {})
        return {
            "key": parent["key"],
            "summary": parent_fields.get("summary", ""),
            "url": f"{self.settings.site_url}/browse/{parent['key']}",
            "status": parent_fields.get("status", {}).get("name", ""),
            "issue_type": parent_fields.get("issuetype", {}).get("name", "Epic"),
        }

    @staticmethod
    def partition_issues_by_type(issues: list[dict]) -> dict[str, list[dict]]:
        buckets: dict[str, list[dict]] = {
            "epics": [],
            "stories": [],
            "tests": [],
            "other": [],
        }
        for issue in issues:
            itype = (issue.get("issue_type") or "").lower()
            if "epic" in itype:
                buckets["epics"].append(issue)
            elif "story" in itype or itype == "user story":
                buckets["stories"].append(issue)
            elif "test" in itype:
                buckets["tests"].append(issue)
            else:
                buckets["other"].append(issue)
        return buckets

    @staticmethod
    def _adf_description(text: str) -> dict:
        paragraphs = []
        for block in text.split("\n\n"):
            lines = block.split("\n")
            content = []
            for line in lines:
                if line.startswith("*") and line.endswith("*"):
                    content.append(
                        {
                            "type": "text",
                            "text": line.strip("*"),
                            "marks": [{"type": "em"}],
                        }
                    )
                else:
                    content.append({"type": "text", "text": line + "\n"})
            paragraphs.append(
                {
                    "type": "paragraph",
                    "content": content or [{"type": "text", "text": ""}],
                }
            )
        return {"type": "doc", "version": 1, "content": paragraphs}

    @staticmethod
    def _plain_from_adf(adf: dict | None) -> str:
        if not adf:
            return ""

        def walk(node) -> str:
            if isinstance(node, dict):
                if node.get("type") == "text":
                    return node.get("text", "")
                return "".join(walk(c) for c in node.get("content", []))
            if isinstance(node, list):
                return "".join(walk(n) for n in node)
            return ""

        return walk(adf)
