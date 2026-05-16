# Confluence + Jira CrewAI Integration

Multi-agent [CrewAI](https://docs.crewai.com) workflow that:

1. **Writes requirements** to [Confluence](https://asingla102.atlassian.net/wiki/spaces/~7120208376f76920564e5091de0bbc03da3652/overview)
2. **Creates a Jira Epic** per document and **one Story per REQ-XXX** requirement
3. **Creates test cases** in [Jira](https://asingla102.atlassian.net/jira/projects) (optional validation layer)
4. **Maintains a traceability matrix** mapping requirements → epic → stories → tests

## Architecture

```mermaid
flowchart LR
    User[User prompt] --> Crew[CrewAI Crew]
    Crew --> DocAgent[Documentation Writer]
    Crew --> POAgent[Product Owner]
    Crew --> QAAgent[QA Engineer]
    Crew --> TraceAgent[Traceability Analyst]
    DocAgent --> Confluence[(Confluence)]
    POAgent --> Jira[(Jira Epic + Stories)]
    QAAgent --> Jira
    TraceAgent --> Matrix[Traceability Matrix]
    Matrix --> Confluence
```

| Agent | Responsibility | Tools |
|-------|----------------|-------|
| Documentation Writer | Confluence pages with `REQ-001` IDs | `confluence_write_page` |
| Product Owner | 1 Epic per doc + 1 Story per REQ | `jira_create_epic`, `jira_create_story` |
| QA Engineer | Test cases per requirement | `jira_create_test_case` |
| Traceability Analyst | Coverage matrix page | `update_traceability_matrix` |

### Workflow after a requirements document is created

1. **Epic** — title matches the Confluence document; description links to the page URL.
2. **Stories** — one per `REQ-XXX`, parented under the epic, labeled with the same `REQ-XXX`.
3. **Tests** — optional; labeled with `REQ-XXX` for matrix coverage.
4. **Matrix** — columns: Requirement | Epic | Story | Test | Coverage.

### Traceability convention

- Confluence: `REQ-001`, `REQ-002`, … in headings or body.
- Jira stories/tests: label `REQ-001` (same ID).
- Epic: one per requirements document (label `requirements-epic`).

### Coverage statuses

| Status | Meaning |
|--------|---------|
| Fully Covered | Story + test exist for the REQ |
| Partial | Story or test only |
| Not Covered | No linked Jira items |

## Prerequisites

1. **Atlassian API token** — [Create one](https://id.atlassian.com/manage-profile/security/api-tokens)
2. **Jira project** with **Epic** and **Story** issue types (Scrum/Kanban software project)
3. **Team-managed project** (default) — stories link to epics via the `parent` field; no custom field needed
4. **OpenAI API key** — for CrewAI

## Setup

```bash
cd confluence_jira_integration
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

### Configure `.env`

| Variable | Example |
|----------|---------|
| `JIRA_PROJECT_KEY` | PROJ |
| `JIRA_PROJECT_STYLE` | `team-managed` |
| `JIRA_EPIC_ISSUE_TYPE` | Epic |
| `JIRA_STORY_ISSUE_TYPE` | Story |
| `JIRA_TEST_ISSUE_TYPE` | Test (or Story if no Test type) |

```bash
py -3 scripts/verify_connection.py
py -3 main.py --pipeline
py -3 main.py "Document payment flow..."   # needs valid OPENAI_API_KEY
```

**`--pipeline`** runs the full flow without OpenAI (direct Confluence + Jira APIs).

## Example Confluence content

```markdown
# Payment Module Requirements

## REQ-001: Successful card payment
User can pay with a valid card.

**Acceptance criteria:**
- Order status becomes Paid

## REQ-002: Declined card handling
Invalid cards show a clear error.
```

**Jira result:** Epic `PROJ-10` → Stories `PROJ-11` (REQ-001), `PROJ-12` (REQ-002).

## Troubleshooting

| Error | Fix |
|-------|-----|
| Epic issue type invalid | Enable Epics in project settings; set `JIRA_EPIC_ISSUE_TYPE` |
| Story cannot link to epic | Confirm `JIRA_PROJECT_STYLE=team-managed` and Epics are enabled in project settings |
| No Test issue type | Set `JIRA_TEST_ISSUE_TYPE=Story` or skip QA task |
