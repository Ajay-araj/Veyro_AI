"""Write backend/sample_resume.pdf: a made-up resume the tests use.

Everyone in it is fictional (example.com email, placeholder phone), so the
file is safe to commit. Run from backend/:  python scripts/make_sample_resume.py
"""

from pathlib import Path

import pymupdf

OUT = Path(__file__).resolve().parent.parent / "sample_resume.pdf"

RESUME = """\
ARJUN MEHTA
Full-Stack Developer | Bengaluru, India
arjun.mehta@example.com | +91 90000 00000 | github.com/example-arjun

SUMMARY
Full-stack developer with two years of experience building web applications with React,
TypeScript, Node.js and Python. Comfortable across the stack, from REST API design and
PostgreSQL schemas to responsive front ends and Docker-based deployments.

SKILLS
Languages: Python, JavaScript, TypeScript, SQL, HTML, CSS
Frameworks: React, Node.js, Express.js, FastAPI, Django, Tailwind CSS
Data and tools: PostgreSQL, MongoDB, Redis, Docker, Git, Linux, REST, GraphQL, CI/CD

EXPERIENCE
Software Engineer, Example Tech Pvt Ltd, Bengaluru (Jul 2024 - Present)
- Built a React and TypeScript dashboard used by 40 internal support agents.
- Designed REST APIs in Node.js and Express.js backed by PostgreSQL.
- Cut page load time by 35% by adding Redis caching and code splitting.
- Set up Docker images and a CI/CD pipeline for automated tests and deploys.

Software Engineering Intern, Sample Labs, Pune (Jan 2024 - Jun 2024)
- Wrote FastAPI endpoints and SQL queries for a reporting service.
- Added unit tests with pytest, raising coverage from 52% to 81%.

PROJECTS
Task Tracker: React, TypeScript, Node.js, MongoDB
A kanban-style task manager with drag-and-drop boards, user login with JWT, and
real-time updates over WebSockets.

Job Board API: Python, FastAPI, PostgreSQL, Docker
A REST API for posting and searching jobs, with full-text search, pagination and
an OpenAPI specification.

Portfolio Site: Next.js, Tailwind CSS
A personal site with a blog written in Markdown and deployed with a CI/CD pipeline.

EDUCATION
B.E. Computer Science, Example Institute of Technology, Bengaluru (2020 - 2024), CGPA 8.4

CERTIFICATIONS
AWS Certified Cloud Practitioner (2024)
"""


def main() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)  # A4 in points
    rect = pymupdf.Rect(48, 48, 547, 794)
    left = page.insert_textbox(rect, RESUME, fontsize=9.5, fontname="helv", lineheight=1.25)
    if left < 0:
        raise SystemExit("Resume text did not fit on one page; shorten it.")
    doc.set_metadata({"title": "Sample resume (fictional)", "author": "Veyro AI tests"})
    doc.save(OUT)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
