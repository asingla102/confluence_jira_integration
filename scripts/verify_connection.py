"""Quick check that Atlassian credentials and project keys work."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import get_settings
from src.clients.confluence_client import ConfluenceClient
from src.clients.jira_client import JiraClient


def main() -> None:
    settings = get_settings()
    print(f"Site: {settings.site_url}")
    print(f"Confluence space: {settings.confluence_space_key}")
    raw_project = __import__("os").getenv("JIRA_PROJECT_KEY", "")
    print(f"Jira project: {settings.jira_project_key or '(not set)'}")
    if raw_project and raw_project.strip() != settings.jira_project_key:
        print(
            f"  Note: JIRA_PROJECT_KEY was '{raw_project}' — using project key "
            f"'{settings.jira_project_key}' (issue keys include -NUMBER suffix)"
        )
    print(f"Jira project style: {settings.jira_project_style}")

    confluence = ConfluenceClient(settings)
    try:
        cql = f'space = "{settings.confluence_space_key}" AND type = page'
        pages = confluence.search_pages(cql, limit=3)
        print(f"Confluence OK — found {len(pages)} page(s) in space")
    except Exception as e:
        print(f"Confluence FAILED: {e}")
        sys.exit(1)

    if not settings.jira_project_key:
        print("Skipping Jira (set JIRA_PROJECT_KEY in .env)")
        return

    jira = JiraClient(settings)
    try:
        import requests
        from requests.auth import HTTPBasicAuth

        proj_resp = requests.get(
            f"{settings.jira_url}/rest/api/3/project/search",
            auth=HTTPBasicAuth(settings.email, settings.api_token),
            params={"maxResults": 20},
            timeout=60,
        )
        proj_resp.raise_for_status()
        projects = proj_resp.json().get("values", [])
        keys = [p.get("key") for p in projects]
        print(f"Jira OK — visible projects: {', '.join(keys) or '(none)'}")
        if settings.jira_project_key and settings.jira_project_key not in keys:
            print(
                f"  Warning: JIRA_PROJECT_KEY='{settings.jira_project_key}' not in "
                f"accessible projects. Update .env to one of: {', '.join(keys)}"
            )
        issues = jira.search_issues(max_results=3)
        print(f"  Sampled {len(issues)} issue(s) in project {settings.jira_project_key}")
    except Exception as e:
        print(f"Jira FAILED: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
