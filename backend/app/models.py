"""SQLAlchemy ORM models matching the existing veyro_memory.db schema."""

from sqlalchemy import Column, ForeignKey, Integer, String, Text

from app.database import Base, UTCDateTime


class UserMemory(Base):
    """Stores persistent user career memories."""

    __tablename__ = "user_memories"

    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(100), nullable=False)
    memory = Column(Text, nullable=False)


class Resume(Base):
    """Stores uploaded resume metadata and extracted PDF text."""

    __tablename__ = "resumes"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String(255), nullable=False)
    # Name of the file actually written to uploads/ (unique per upload).
    # NULL for rows created before this column existed.
    stored_filename = Column(String(255), nullable=True)
    extracted_text = Column(Text, nullable=False)


class JobDescription(Base):
    """Stores user-submitted job descriptions for RAG indexing and retrieval."""

    __tablename__ = "job_descriptions"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    company = Column(String(255), nullable=True)
    description = Column(Text, nullable=False)
    created_at = Column(UTCDateTime(), nullable=False)


class LearningResource(Base):
    """Stores manually supplied career documents or learning resources."""

    __tablename__ = "learning_resources"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    filename = Column(String(255), nullable=False)
    source_info = Column(String(500), nullable=True)
    content = Column(Text, nullable=False)
    created_at = Column(UTCDateTime(), nullable=False)


class DiscoveredJob(Base):
    """Stores normalized job listings retrieved from permitted job sources."""

    __tablename__ = "discovered_jobs"

    id = Column(Integer, primary_key=True, index=True)
    external_id = Column(String(255), nullable=True)
    source = Column(String(100), nullable=False)
    source_url = Column(String(1000), nullable=False, unique=True)
    dedupe_key = Column(String(255), nullable=False, index=True)
    title = Column(String(255), nullable=False)
    company = Column(String(255), nullable=True)
    location = Column(String(255), nullable=True)
    work_mode = Column(String(50), nullable=True)
    experience_required = Column(String(255), nullable=True)
    required_skills_json = Column(Text, nullable=False, default="[]")
    description = Column(Text, nullable=False)
    posted_at = Column(UTCDateTime(), nullable=True, index=True)
    retrieved_at = Column(UTCDateTime(), nullable=False)
    # Yearly salary range when the source gives one (Adzuna only).
    salary_min = Column(Integer, nullable=True)
    salary_max = Column(Integer, nullable=True)
    salary_currency = Column(String(8), nullable=True)


class JobApplication(Base):
    """A job the user is applying to, with the drafted cover letter and status.

    Title, company and URL are copied from the listing, because stored
    listings are purged after a few weeks while the application stays.
    """

    __tablename__ = "job_applications"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, nullable=True, index=True)
    title = Column(String(255), nullable=False)
    company = Column(String(255), nullable=True)
    location = Column(String(255), nullable=True)
    source = Column(String(100), nullable=True)
    source_url = Column(String(1000), nullable=False, unique=True)
    status = Column(String(30), nullable=False, default="applied")
    cover_letter = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(UTCDateTime(), nullable=False)
    updated_at = Column(UTCDateTime(), nullable=False)


class UserProfile(Base):
    """The one local user's job-search profile (there is no login)."""

    __tablename__ = "user_profile"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=True)
    target_role = Column(String(255), nullable=True)
    location = Column(String(255), nullable=True)
    work_mode = Column(String(50), nullable=True)
    experience_level = Column(String(100), nullable=True)
    expected_monthly_salary = Column(Integer, nullable=True)
    default_resume_id = Column(Integer, nullable=True)
    updated_at = Column(UTCDateTime(), nullable=False)


class Conversation(Base):
    """One chat in the sidebar history."""

    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    created_at = Column(UTCDateTime(), nullable=False)
    updated_at = Column(UTCDateTime(), nullable=False, index=True)


class ConversationMessage(Base):
    """A message in a conversation. payload_json keeps the job cards and other UI data."""

    __tablename__ = "conversation_messages"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(
        Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    content_english = Column(Text, nullable=True)
    payload_json = Column(Text, nullable=True)
    created_at = Column(UTCDateTime(), nullable=False)
