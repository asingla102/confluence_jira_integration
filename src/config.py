import os
import re
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

_ISSUE_KEY_PATTERN = re.compile(r"^([A-Za-z][A-Za-z0-9]+)-\d+$")
_PLACEHOLDER_OPENAI_KEYS = frozenset(
    {"", "your-openai-key", "sk-your-key", "sk-..."}
)


def normalize_jira_project_key(raw: str) -> str:
    key = raw.strip()
    match = _ISSUE_KEY_PATTERN.match(key)
    if match:
        return match.group(1).upper()
    return key.upper()


def openai_key_configured() -> bool:
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if key in _PLACEHOLDER_OPENAI_KEYS:
        return False
    return key.startswith("sk-")


@dataclass(frozen=True)
class Settings:
    email: str
    api_token: str
    site_url: str
    confluence_space_key: str
    jira_project_key: str
    jira_epic_issue_type: str
    jira_story_issue_type: str
    jira_test_issue_type: str
    jira_project_style: str
    jira_epic_link_field: str | None
    confluence_parent_page_id: str | None
    traceability_page_title: str
    openai_model: str

    @property
    def confluence_url(self) -> str:
        return f"{self.site_url}/wiki"

    @property
    def jira_url(self) -> str:
        return self.site_url


def get_settings() -> Settings:
    email = os.getenv("ATLASSIAN_EMAIL", "")
    api_token = os.getenv("ATLASSIAN_API_TOKEN", "")
    if not email or not api_token:
        raise ValueError(
            "Set ATLASSIAN_EMAIL and ATLASSIAN_API_TOKEN in .env "
            "(see .env.example)"
        )

    project_style = os.getenv("JIRA_PROJECT_STYLE", "team-managed").strip().lower()
    epic_link = os.getenv("JIRA_EPIC_LINK_FIELD", "").strip() or None
    if project_style == "team-managed":
        epic_link = None

    return Settings(
        email=email,
        api_token=api_token,
        site_url=os.getenv("ATLASSIAN_SITE", "https://asingla102.atlassian.net").rstrip("/"),
        confluence_space_key=os.getenv(
            "CONFLUENCE_SPACE_KEY",
            "~7120208376f76920564e5091de0bbc03da3652",
        ),
        jira_project_key=normalize_jira_project_key(
            os.getenv("JIRA_PROJECT_KEY", "")
        ),
        jira_epic_issue_type=os.getenv("JIRA_EPIC_ISSUE_TYPE", "Epic"),
        jira_story_issue_type=os.getenv("JIRA_STORY_ISSUE_TYPE", "Story"),
        jira_test_issue_type=os.getenv("JIRA_TEST_ISSUE_TYPE", "Test"),
        jira_project_style=project_style,
        jira_epic_link_field=epic_link,
        confluence_parent_page_id=os.getenv("CONFLUENCE_PARENT_PAGE_ID") or None,
        traceability_page_title=os.getenv(
            "TRACEABILITY_PAGE_TITLE", "Requirements Traceability Matrix"
        ),
        openai_model=os.getenv("OPENAI_MODEL_NAME", "gpt-4o-mini"),
    )
