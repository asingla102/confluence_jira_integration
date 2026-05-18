"""Sync requirement-linked Jira work into Xray Test Plan/Test Execution.

Prerequisites:
  1. Enable Xray issue types in the configured Jira project:
     Xray Test, Test Plan, Test Execution.
  2. Add XRAY_CLIENT_ID and XRAY_CLIENT_SECRET to .env from
     Xray Global Settings > API Keys.

The script is intentionally conservative: it creates execution containers and
links coverage, but it does not mark tests as passed without real execution
evidence.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from html import unescape
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

load_dotenv()

from src.clients.confluence_client import ConfluenceClient
from src.clients.jira_client import JiraClient
from src.config import get_settings

XRAY_BASE_URL = os.getenv("XRAY_BASE_URL", "https://xray.cloud.getxray.app").rstrip("/")
XRAY_TEST_TYPE = os.getenv("XRAY_TEST_ISSUE_TYPE", "Xray Test")
XRAY_TEST_PLAN_TYPE = os.getenv("XRAY_TEST_PLAN_ISSUE_TYPE", "Test Plan")
XRAY_TEST_EXECUTION_TYPE = os.getenv("XRAY_TEST_EXECUTION_ISSUE_TYPE", "Test Execution")


@dataclass
class RequirementTrace:
    req_id: str
    title: str
    story_keys: list[str]
    legacy_test_keys: list[str]
    epic_keys: list[str]


class XrayClient:
    def __init__(self) -> None:
        client_id = os.getenv("XRAY_CLIENT_ID", "").strip()
        client_secret = os.getenv("XRAY_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            raise RuntimeError(
                "Set XRAY_CLIENT_ID and XRAY_CLIENT_SECRET in .env. "
                "Create them in Xray Global Settings > API Keys."
            )
        resp = requests.post(
            f"{XRAY_BASE_URL}/api/v2/authenticate",
            json={"client_id": client_id, "client_secret": client_secret},
            timeout=60,
        )
        resp.raise_for_status()
        self.token = resp.json()

    def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict:
        resp = requests.post(
            f"{XRAY_BASE_URL}/api/v2/graphql",
            headers={"Authorization": f"Bearer {self.token}"},
            json={"query": query, "variables": variables or {}},
            timeout=60,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("errors"):
            raise RuntimeError(data["errors"])
        return data["data"]

    def create_test(self, project_key: str, req: RequirementTrace) -> tuple[str, str]:
        mutation = """
        mutation CreateRequirementTest($jira: JSON!, $definition: String!) {
          createTest(
            testType: { name: "Generic" },
            unstructured: $definition,
            jira: $jira
          ) {
            test { issueId jira(fields: ["key"]) }
            warnings
          }
        }
        """
        jira_fields = {
            "fields": {
                "project": {"key": project_key},
                "summary": f"Xray {req.req_id}: {req.title}",
                "labels": ["xray-sync", "voltgrid", req.req_id],
            }
        }
        definition = (
            f"Requirement: {req.req_id}\n"
            f"Verify {req.title}.\n\n"
            f"Linked story/stories: {', '.join(req.story_keys) or 'None'}\n"
            f"Legacy Jira test(s): {', '.join(req.legacy_test_keys) or 'None'}"
        )
        result = self.graphql(
            mutation, {"jira": jira_fields, "definition": definition}
        )["createTest"]["test"]
        return result["jira"]["key"], result["issueId"]

    def create_test_plan(
        self, project_key: str, summary: str, test_issue_ids: list[str]
    ) -> tuple[str, str]:
        mutation = """
        mutation CreatePlan($tests: [String], $jira: JSON!) {
          createTestPlan(testIssueIds: $tests, jira: $jira) {
            testPlan { issueId jira(fields: ["key"]) }
            warnings
          }
        }
        """
        jira_fields = {
            "fields": {
                "project": {"key": project_key},
                "summary": summary,
                "labels": ["xray-sync", "voltgrid", "requirement-coverage"],
            }
        }
        result = self.graphql(
            mutation, {"tests": test_issue_ids, "jira": jira_fields}
        )["createTestPlan"]["testPlan"]
        return result["jira"]["key"], result["issueId"]

    def create_test_execution(
        self, project_key: str, summary: str, test_issue_ids: list[str]
    ) -> tuple[str, str]:
        mutation = """
        mutation CreateExecution($tests: [String], $jira: JSON!) {
          createTestExecution(testIssueIds: $tests, jira: $jira) {
            testExecution { issueId jira(fields: ["key"]) }
            warnings
          }
        }
        """
        jira_fields = {
            "fields": {
                "project": {"key": project_key},
                "summary": summary,
                "labels": ["xray-sync", "voltgrid", "requirement-coverage"],
            }
        }
        result = self.graphql(
            mutation, {"tests": test_issue_ids, "jira": jira_fields}
        )["createTestExecution"]["testExecution"]
        return result["jira"]["key"], result["issueId"]

    def add_execution_to_plan(self, plan_id: str, execution_id: str) -> None:
        mutation = """
        mutation LinkExecution($plan: String!, $executions: [String]!) {
          addTestExecutionsToTestPlan(
            issueId: $plan,
            testExecIssueIds: $executions
          ) {
            addedTestExecutions
            warning
          }
        }
        """
        self.graphql(mutation, {"plan": plan_id, "executions": [execution_id]})


def adf(text: str) -> dict:
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {
                "type": "paragraph",
                "content": [{"type": "text", "text": line or " "}],
            }
            for line in text.splitlines()
        ],
    }


def get_project_issue_types(settings) -> set[str]:
    resp = requests.get(
        f"{settings.jira_url}/rest/api/3/project/{settings.jira_project_key}",
        auth=HTTPBasicAuth(settings.email, settings.api_token),
        params={"expand": "issueTypes"},
        timeout=60,
    )
    resp.raise_for_status()
    return {issue_type["name"] for issue_type in resp.json().get("issueTypes", [])}


def require_xray_issue_types(settings) -> None:
    available = get_project_issue_types(settings)
    missing = {
        XRAY_TEST_TYPE,
        XRAY_TEST_PLAN_TYPE,
        XRAY_TEST_EXECUTION_TYPE,
    } - available
    if missing:
        raise RuntimeError(
            "Xray is installed, but these issue types are not enabled for "
            f"project {settings.jira_project_key}: {', '.join(sorted(missing))}.\n"
            "In Jira project settings, add the Xray issue types to this project "
            "or its issue type scheme, then rerun this script."
        )


def requirement_traces(settings) -> list[RequirementTrace]:
    confluence = ConfluenceClient(settings)
    jira = JiraClient(settings)

    requirements: list[dict] = []
    cql = f'space = "{settings.confluence_space_key}" AND type = page AND text ~ "REQ-"'
    for page in confluence.search_pages(cql, limit=50):
        html = page.get("body", {}).get("storage", {}).get("value", "")
        requirements.extend(ConfluenceClient.extract_requirements_from_html(html))

    jira_map = jira.get_issues_linked_to_requirements()
    traces: list[RequirementTrace] = []
    seen: set[str] = set()
    for req in requirements:
        req_id = req["id"]
        if req_id in seen:
            continue
        seen.add(req_id)
        parts = JiraClient.partition_issues_by_type(jira_map.get(req_id, []))
        traces.append(
            RequirementTrace(
                req_id=req_id,
                title=unescape(req.get("title", req_id)),
                story_keys=[issue["key"] for issue in parts["stories"]],
                legacy_test_keys=[issue["key"] for issue in parts["tests"]],
                epic_keys=[issue["key"] for issue in parts["epics"]],
            )
        )
    return sorted(traces, key=lambda item: item.req_id)


def existing_xray_tests(jira: JiraClient) -> dict[str, tuple[str, str]]:
    issues = jira.search_issues(
        jql=(
            f'project = "{jira.settings.jira_project_key}" '
            f'AND issuetype = "{XRAY_TEST_TYPE}" AND labels in (xray-sync) '
            "ORDER BY created DESC"
        ),
        max_results=200,
    )
    existing: dict[str, tuple[str, str]] = {}
    for issue in issues:
        for label in issue.get("fields", {}).get("labels", []):
            if label.upper().startswith("REQ-"):
                existing[label.upper()] = (issue["key"], issue["id"])
    return existing


def link_issues(jira: JiraClient, outward_key: str, inward_key: str) -> None:
    try:
        jira._request(
            "POST",
            "/issueLink",
            json={
                "type": {"name": "Test"},
                "outwardIssue": {"key": outward_key},
                "inwardIssue": {"key": inward_key},
            },
        )
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 400:
            return
        raise


def main() -> None:
    settings = get_settings()
    require_xray_issue_types(settings)

    jira = JiraClient(settings)
    xray = XrayClient()
    traces = requirement_traces(settings)
    existing_tests = existing_xray_tests(jira)

    xray_test_ids: list[str] = []
    xray_test_keys: list[str] = []
    for trace in traces:
        if trace.req_id in existing_tests:
            test_key, test_id = existing_tests[trace.req_id]
            print(f"Reused Xray Test {test_key} <- {trace.req_id}")
        else:
            test_key, test_id = xray.create_test(settings.jira_project_key, trace)
            print(f"Created Xray Test {test_key} <- {trace.req_id}")
        xray_test_keys.append(test_key)
        xray_test_ids.append(test_id)
        for story_key in trace.story_keys:
            link_issues(jira, test_key, story_key)

    plan_key, plan_id = xray.create_test_plan(
        settings.jira_project_key,
        "VoltGrid Requirement Coverage Test Plan",
        xray_test_ids,
    )
    execution_key, execution_id = xray.create_test_execution(
        settings.jira_project_key,
        "VoltGrid Requirement Coverage Test Execution",
        xray_test_ids,
    )
    xray.add_execution_to_plan(plan_id, execution_id)

    print("\nXray sync complete")
    print(f"Test Plan: {settings.site_url}/browse/{plan_key}")
    print(f"Test Execution: {settings.site_url}/browse/{execution_key}")
    print(f"Xray Tests: {', '.join(xray_test_keys)}")
    print("Execution status: created, pending real execution results")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Xray sync failed: {exc}", file=sys.stderr)
        sys.exit(1)
