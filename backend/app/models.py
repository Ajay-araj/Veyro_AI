"""SQLAlchemy ORM models for Veyro AI (SQLite locally, Postgres/Supabase hosted)."""

import json

from sqlalchemy import Boolean, Column, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, false
from sqlalchemy.orm import declared_attr
from sqlalchemy.types import TypeDecorator, UserDefinedType

from app.database import Base, UTCDateTime


class User(Base):
    """A person using Veyro. Row 1 is the built-in local user."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String(320), nullable=True, unique=True)
    name = Column(String(120), nullable=True)
    # Identity from the sign-in provider (e.g. the Supabase auth user id).
    auth_subject = Column(String(255), nullable=True, unique=True)
    created_at = Column(UTCDateTime(), nullable=False)


class OwnedMixin:
    """Tables holding one user's data. Queries on them are filtered to the
    session's user automatically (see app.database)."""

    @declared_attr
    def user_id(cls):
        return Column(
            Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
        )


class UserMemory(OwnedMixin, Base):
    """Stores persistent user career memories."""

    __tablename__ = "user_memories"

    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(100), nullable=False)
    memory = Column(Text, nullable=False)


class Resume(OwnedMixin, Base):
    """Stores uploaded resume metadata and extracted PDF text."""

    __tablename__ = "resumes"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String(255), nullable=False)
    # Name of the file actually written to uploads/ (unique per upload).
    # NULL for rows created before this column existed.
    stored_filename = Column(String(255), nullable=True)
    extracted_text = Column(Text, nullable=False)
    # The original PDF, so it can be attached to applications on any server
    # (hosted servers lose files written to disk when they restart).
    file_data = Column(LargeBinary, nullable=True)


class JobDescription(OwnedMixin, Base):
    """Stores user-submitted job descriptions for RAG indexing and retrieval."""

    __tablename__ = "job_descriptions"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    company = Column(String(255), nullable=True)
    description = Column(Text, nullable=False)
    created_at = Column(UTCDateTime(), nullable=False)


class LearningResource(OwnedMixin, Base):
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


class JobApplication(OwnedMixin, Base):
    """A job the user is applying to, with the drafted cover letter and status.

    Title, company and URL are copied from the listing, because stored
    listings are purged after a few weeks while the application stays.
    """

    __tablename__ = "job_applications"
    __table_args__ = (UniqueConstraint("user_id", "source_url", name="uq_job_applications_user_url"),)

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, nullable=True, index=True)
    title = Column(String(255), nullable=False)
    company = Column(String(255), nullable=True)
    location = Column(String(255), nullable=True)
    source = Column(String(100), nullable=True)
    source_url = Column(String(1000), nullable=False)
    status = Column(String(30), nullable=False, default="applied")
    cover_letter = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(UTCDateTime(), nullable=False)
    updated_at = Column(UTCDateTime(), nullable=False)
    # Demo applications (for showing the app) are kept apart from real ones.
    is_demo = Column(Boolean, nullable=False, default=False, server_default=false())
    applied_via = Column(String(20), nullable=True)  # "email" or "link"
    contact_email = Column(String(255), nullable=True)
    # Demo only: when the simulated company reply (accepted / rejected) arrives.
    reply_due_at = Column(UTCDateTime(), nullable=True)
    # Interview arranged by the company (demo replies fill these in).
    interview_at = Column(UTCDateTime(), nullable=True)
    interview_mode = Column(String(20), nullable=True)  # "online" or "in_person"
    interview_place = Column(String(500), nullable=True)
    interviewer_name = Column(String(255), nullable=True)
    interviewer_email = Column(String(255), nullable=True)


class InboxMessage(OwnedMixin, Base):
    """A message in the user's Messages section: company replies, interview
    invites, support requests and the emails the user sent from Veyro."""

    __tablename__ = "inbox_messages"

    id = Column(Integer, primary_key=True, index=True)
    application_id = Column(Integer, nullable=True, index=True)
    direction = Column(String(3), nullable=False)  # "in" (to the user) or "out" (from the user)
    kind = Column(String(20), nullable=False)  # reply, interview, support, sent
    sender_name = Column(String(255), nullable=True)
    sender_email = Column(String(255), nullable=True)
    recipient_email = Column(String(255), nullable=True)
    subject = Column(String(500), nullable=False)
    body = Column(Text, nullable=False)
    is_demo = Column(Boolean, nullable=False, default=False, server_default=false())
    is_read = Column(Boolean, nullable=False, default=False, server_default=false())
    # True when a real email was also delivered (not only shown in Veyro).
    emailed = Column(Boolean, nullable=False, default=False, server_default=false())
    created_at = Column(UTCDateTime(), nullable=False)


class UserProfile(OwnedMixin, Base):
    """A user's job-search profile (one row per user)."""

    __tablename__ = "user_profile"
    __table_args__ = (UniqueConstraint("user_id", name="uq_user_profile_user"),)

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=True)
    target_role = Column(String(255), nullable=True)
    location = Column(String(255), nullable=True)
    work_mode = Column(String(50), nullable=True)
    experience_level = Column(String(100), nullable=True)
    expected_monthly_salary = Column(Integer, nullable=True)
    default_resume_id = Column(Integer, nullable=True)
    updated_at = Column(UTCDateTime(), nullable=False)


class Conversation(OwnedMixin, Base):
    """One chat in the sidebar history."""

    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    created_at = Column(UTCDateTime(), nullable=False)
    updated_at = Column(UTCDateTime(), nullable=False, index=True)


class ConversationMessage(OwnedMixin, Base):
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


EMBEDDING_DIMENSIONS = 768


class _PgVectorParam(UserDefinedType):
    """Postgres side of EmbeddingVector.

    String types make SQLAlchemy's psycopg dialect send "%(x)s::VARCHAR", and
    Postgres won't assign a varchar to a vector column. This type adds no cast,
    so psycopg sends the text untyped and Postgres parses it as a vector.
    """

    cache_ok = True

    def get_col_spec(self, **_kw) -> str:
        return f"vector({EMBEDDING_DIMENSIONS})"


class EmbeddingVector(TypeDecorator):
    """A list of floats stored as "[0.1,0.2,...]".

    That text is both JSON and pgvector's input format, so the same value
    works in a SQLite TEXT column and in a Postgres vector(768) column.
    """

    impl = Text
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(_PgVectorParam())
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return "[" + ",".join(repr(float(x)) for x in value) + "]"

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, str):
            return [float(x) for x in json.loads(value)]
        return [float(x) for x in value]  # pgvector adapter registered


class KnowledgeChunk(OwnedMixin, Base):
    """One embedded chunk of a resume, memory, job description or learning resource.

    Replaces the ChromaDB collection. On Postgres with pgvector the embedding
    column is vector(768) and similarity search runs in the database.
    """

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("source_type", "source_id", "chunk_index", name="uq_knowledge_chunk"),
    )

    id = Column(Integer, primary_key=True)
    source_type = Column(String(30), nullable=False)
    source_id = Column(Integer, nullable=False)
    chunk_index = Column(Integer, nullable=False)
    text = Column(Text, nullable=False)
    content_hash = Column(String(64), nullable=False)
    metadata_json = Column(Text, nullable=False, default="{}")
    embedding = Column(EmbeddingVector(), nullable=False)
    embedding_model = Column(String(100), nullable=False)
    indexed_at = Column(UTCDateTime(), nullable=False)
