import os

from crewai import Agent, Crew, LLM, Process, Task

from src.config import Settings
from src.tools import (
    create_confluence_tools,
    create_jira_tools,
    create_traceability_tool,
)


def build_crew(settings: Settings, user_request: str) -> Crew:
    llm = LLM(
        model=settings.openai_model,
        api_key=os.environ["OPENAI_API_KEY"],
    )

    confluence_tools = create_confluence_tools(settings)
    jira_tools = create_jira_tools(settings)
    traceability_tool = create_traceability_tool(settings)

    epic_tool = jira_tools[0]
    story_tool = jira_tools[1]
    test_tool = jira_tools[2]
    list_tool = jira_tools[3]
    read_req_tool = confluence_tools[1]

    documentation_writer = Agent(
        role="Technical Documentation Writer",
        goal=(
            "Produce clear, structured Confluence documentation with numbered "
            "requirements (REQ-001, REQ-002, ...) for traceability."
        ),
        backstory=(
            "You are a senior technical writer who documents software requirements "
            "in Confluence using consistent REQ-XXX identifiers."
        ),
        tools=confluence_tools,
        llm=llm,
        verbose=True,
        allow_delegation=False,
    )

    product_owner = Agent(
        role="Product Owner",
        goal=(
            "When a requirements document is published in Confluence, create one Jira Epic "
            "for the document and one Jira Story per REQ-XXX requirement, linked under that epic."
        ),
        backstory=(
            "You translate Confluence requirements into actionable Jira backlog items. "
            "Each REQ-XXX becomes exactly one story with matching labels."
        ),
        tools=[epic_tool, story_tool, read_req_tool, list_tool],
        llm=llm,
        verbose=True,
        allow_delegation=False,
    )

    qa_engineer = Agent(
        role="QA Test Engineer",
        goal=(
            "Create Jira test cases that validate stories and link each test "
            "to the correct REQ-XXX via labels."
        ),
        backstory=(
            "You design test cases with preconditions, steps, and expected results. "
            "Tests complement the epic/story backlog created from requirements."
        ),
        tools=[test_tool, read_req_tool, list_tool],
        llm=llm,
        verbose=True,
        allow_delegation=False,
    )

    traceability_analyst = Agent(
        role="Traceability Analyst",
        goal=(
            "Maintain an up-to-date traceability matrix in Confluence showing "
            "requirement → epic → story → test coverage."
        ),
        backstory=(
            "You ensure full requirements coverage by mapping Confluence REQ IDs "
            "to Jira epics, stories, and test cases."
        ),
        tools=[traceability_tool] + confluence_tools + jira_tools,
        llm=llm,
        verbose=True,
        allow_delegation=False,
    )

    doc_task = Task(
        description=(
            f"Based on this user request, write or update Confluence documentation:\n\n"
            f"{user_request}\n\n"
            "Use confluence_write_page. Structure content with ## headings. "
            "Assign each requirement a unique ID: REQ-001, REQ-002, etc. "
            "Include acceptance criteria per requirement. "
            "Return the page title and URL in your output."
        ),
        expected_output=(
            "Confluence page URL, page title, and list of REQ IDs created."
        ),
        agent=documentation_writer,
    )

    backlog_task = Task(
        description=(
            "Using the Confluence page from the previous task:\n"
            "1. Call confluence_read_requirements to list all REQ-XXX items.\n"
            "2. Call jira_create_epic once — epic summary = document title, "
            "description = overall scope, confluence_page_url = URL from doc task.\n"
            "3. For EACH REQ-XXX, call jira_create_story with:\n"
            "   - summary describing the requirement\n"
            "   - description with user story + acceptance criteria from Confluence\n"
            "   - epic_key from step 2\n"
            "   - requirement_ids = [that REQ id]\n"
            "Create exactly one story per requirement."
        ),
        expected_output=(
            "Epic key/URL and list of story keys created (one per REQ-XXX)."
        ),
        agent=product_owner,
        context=[doc_task],
    )

    test_task = Task(
        description=(
            "Read requirements from Confluence, then create Jira test cases for each REQ-XXX. "
            "Use the epic_key from the backlog task when linking tests. "
            "Each test: summary, preconditions, steps, expected result, requirement_ids label."
        ),
        expected_output="List of created Jira test case keys linked to REQ IDs.",
        agent=qa_engineer,
        context=[doc_task, backlog_task],
    )

    matrix_task = Task(
        description=(
            "Call update_traceability_matrix to publish a Confluence page showing "
            "REQ-XXX requirements with linked epics, stories, tests, and coverage status."
        ),
        expected_output="Traceability matrix page URL and coverage summary.",
        agent=traceability_analyst,
        context=[doc_task, backlog_task, test_task],
    )

    return Crew(
        agents=[documentation_writer, product_owner, qa_engineer, traceability_analyst],
        tasks=[doc_task, backlog_task, test_task, matrix_task],
        process=Process.sequential,
        verbose=True,
    )
