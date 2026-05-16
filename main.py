"""
Confluence + Jira integration entry point.

Usage:
  py -3 main.py --pipeline              # No OpenAI key needed (recommended)
  py -3 main.py --matrix-only
  py -3 main.py "Your prompt"           # Requires valid OPENAI_API_KEY
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.config import get_settings, openai_key_configured
from src.crew import build_crew
from src.pipeline import run_pipeline
from src.tools import create_traceability_tool

DEFAULT_PROMPT = """
Document a sample "User Login" feature for a web application in Confluence.

Include these requirements with REQ-XXX IDs:
- REQ-001: User can log in with valid email and password
- REQ-002: Invalid credentials show an error message
- REQ-003: Account locks after 5 failed attempts

Then create a Jira Epic for this document, one Story per requirement under that epic,
create test cases for each requirement, and update the traceability matrix.
""".strip()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Confluence docs + Jira epics/stories/tests + traceability"
    )
    parser.add_argument(
        "request",
        nargs="?",
        default="",
        help="Natural-language task (CrewAI mode only)",
    )
    parser.add_argument(
        "--matrix-only",
        action="store_true",
        help="Only refresh the traceability matrix",
    )
    parser.add_argument(
        "--pipeline",
        action="store_true",
        help="Run direct API pipeline without OpenAI/CrewAI",
    )
    parser.add_argument(
        "--no-tests",
        action="store_true",
        help="With --pipeline, skip Jira test case creation",
    )
    args = parser.parse_args()

    settings = get_settings()

    if args.matrix_only:
        tool = create_traceability_tool(settings)
        print(tool._run())
        return

    if args.pipeline:
        if not settings.jira_project_key:
            print("Error: set JIRA_PROJECT_KEY in .env", file=sys.stderr)
            sys.exit(1)
        print("Running direct pipeline (no LLM)...\n")
        run_pipeline(settings, create_tests=not args.no_tests)
        print("\n--- Pipeline finished ---")
        return

    if not openai_key_configured():
        print(
            "Error: OPENAI_API_KEY is missing or still set to the placeholder "
            "'your-openai-key'.\n\n"
            "Options:\n"
            "  1. Add a real key to .env and run again\n"
            "  2. Run without OpenAI:  py -3 main.py --pipeline\n",
            file=sys.stderr,
        )
        sys.exit(1)

    os.environ.setdefault("OPENAI_API_KEY", os.getenv("OPENAI_API_KEY", ""))

    user_request = args.request or DEFAULT_PROMPT

    if not settings.jira_project_key:
        print(
            "Warning: JIRA_PROJECT_KEY is not set. Jira operations will fail.\n",
            file=sys.stderr,
        )

    crew = build_crew(settings, user_request)
    result = crew.kickoff(inputs={"user_request": user_request})
    print("\n--- Crew finished ---\n")
    print(result)


if __name__ == "__main__":
    main()
