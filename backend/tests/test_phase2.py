"""Phase 2 unit and integration tests for VEYRO AI RAG pipeline."""

from __future__ import annotations

from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import Base, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.support import fake_embeddings, user_sessionmaker  # noqa: E402
from app.models import Resume, UserMemory  # noqa: E402
from app.routers import chat as chat_router  # noqa: E402
from app.routers import resume as resume_router  # noqa: E402
from app.services.ai_provider import (  # noqa: E402
    AIResponse,
    AIService,
    GeminiProvider,
    GroqProvider,
)
from app.services.chunking_service import (  # noqa: E402
    chunk_document,
    chunk_pages,
    compute_content_hash,
)
from app.services.embedding_service import EmbeddingError, EmbeddingService  # noqa: E402
from app.services.rag_service import RAGService  # noqa: E402
from app.services.retrieval_service import RetrievalService  # noqa: E402


class TestChunkingAndEmbeddings(unittest.TestCase):
    """Verify section-aware chunking and local embedding generation."""

    def test_section_aware_resume_chunking_preserves_sections_and_pages(self) -> None:
        pages = [
            (
                1,
                "PROFESSIONAL SUMMARY\nSoftware Engineer building Python and React apps.\n\n"
                "TECHNICAL SKILLS\nPython, FastAPI, PostgreSQL, React, TypeScript.",
            ),
            (
                2,
                "WORK EXPERIENCE\nFull Stack Developer at Acme Corp building REST APIs.",
            ),
        ]
        chunks = chunk_pages(pages, chunk_size=300, chunk_overlap=50)
        self.assertGreaterEqual(len(chunks), 3)
        self.assertEqual(chunks[0].page_number, 1)
        self.assertEqual(chunks[0].section, "PROFESSIONAL SUMMARY")
        self.assertEqual(chunks[-1].page_number, 2)
        self.assertEqual(chunks[-1].section, "WORK EXPERIENCE")
        self.assertEqual(chunk_document("   "), [])

    def test_content_hash_detects_changes(self) -> None:
        h1 = compute_content_hash("Python  and   FastAPI")
        h2 = compute_content_hash("Python and FastAPI")
        h3 = compute_content_hash("Python and Django")
        self.assertEqual(h1, h2)
        self.assertNotEqual(h1, h3)

    def test_embedding_service_generates_vectors_and_handles_errors(self) -> None:
        emb = fake_embeddings()
        doc_vecs = emb.embed_documents(["Python FastAPI backend", "React frontend"])
        query_vec = emb.embed_query("FastAPI developer")
        self.assertEqual(len(doc_vecs), 2)
        self.assertEqual(len(doc_vecs[0]), len(query_vec))
        self.assertEqual(len(query_vec), 768)

        with self.assertRaises(EmbeddingError):
            emb.embed_query("   ")
        with self.assertRaises(EmbeddingError):
            emb.embed_documents(["valid", "   "])


class TestRAGPipelineAndPersistence(unittest.TestCase):
    """Verify indexing, deduplication, re-indexing, persistence, retrieval, and RAG chat."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.temp_path = Path(self.temp_dir.name)
        self.db_file = self.temp_path / "test_phase2.db"
        self.chroma_dir = self.temp_path / "chroma_db"
        self.uploads_dir = self.temp_path / "uploads"
        self.uploads_dir.mkdir(parents=True, exist_ok=True)

        # Copy sample_resume.pdf so PDF page numbers are extracted during indexing
        shutil.copy2(BACKEND_DIR / "sample_resume.pdf", self.uploads_dir / "sample_resume.pdf")

        self.engine = create_engine(
            f"sqlite:///{self.db_file.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=self.engine)
        self.TestingSessionLocal = user_sessionmaker(self.engine)

        # Seed existing resume & memory records like veyro_memory.db
        db = self.TestingSessionLocal()
        try:
            db.add(UserMemory(category="skill", memory="Knows Python and FastAPI"))
            db.add(UserMemory(category="career_goal", memory="Become an AI Engineer"))
            sample_text = (
                "PROFESSIONAL SUMMARY\nSoftware Engineer skilled in JavaScript, TypeScript, React, Node.js.\n"
                "WORK EXPERIENCE\nFull Stack Developer Trainee."
            )
            db.add(
                Resume(
                    filename="sample_resume.pdf",
                    stored_filename="sample_resume.pdf",
                    extracted_text=sample_text,
                )
            )
            db.commit()
        finally:
            db.close()

        self.rag_service = RAGService(
            session_factory=self.TestingSessionLocal,
            embedding_service=fake_embeddings(),
            uploads_dir=self.uploads_dir,
        )
        self.app = create_app(rag_service=self.rag_service)

        def override_get_db():
            session = self.TestingSessionLocal()
            try:
                yield session
            finally:
                session.close()

        self.app.dependency_overrides[get_db] = override_get_db
        self.orig_uploads_dir = resume_router.UPLOADS_DIR
        resume_router.UPLOADS_DIR = self.uploads_dir

        self.mock_ai_service = MagicMock(spec=AIService)
        self.app.state.ai_service = self.mock_ai_service
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        resume_router.UPLOADS_DIR = self.orig_uploads_dir
        self.app.dependency_overrides.clear()
        self.rag_service.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_index_resumes_memories_dedup_reindex_and_delete(self) -> None:
        # 1. Index resumes (first time)
        res1 = self.client.post("/rag/index/resumes")
        self.assertEqual(res1.status_code, 200)
        d1 = res1.json()
        self.assertEqual(d1["indexed"], 1)
        self.assertGreater(d1["total_chunks"], 1)

        # 2. Prevent duplicate indexing on second run
        res2 = self.client.post("/rag/index/resumes")
        self.assertEqual(res2.status_code, 200)
        d2 = res2.json()
        self.assertEqual(d2["indexed"], 0)
        self.assertEqual(d2["skipped_duplicate"], 1)

        # 3. Index existing memories
        mem_res = self.client.post("/rag/index/memories")
        self.assertEqual(mem_res.status_code, 200)
        self.assertEqual(mem_res.json()["indexed"], 2)

        # 4. Re-indexing updates when source content changes
        db = self.TestingSessionLocal()
        try:
            mem = db.query(UserMemory).first()
            mem.memory = "Knows Python, FastAPI, and ChromaDB vector search"
            db.commit()
        finally:
            db.close()

        mem_res2 = self.client.post("/rag/index/memories")
        self.assertEqual(mem_res2.status_code, 200)
        self.assertEqual(mem_res2.json()["updated"], 1)
        self.assertEqual(mem_res2.json()["skipped_duplicate"], 1)

        # 5. Job description & learning resource indexing
        job_resp = self.client.post(
            "/rag/jobs",
            json={
                "title": "Junior AI Backend Engineer",
                "company": "Veyro Labs",
                "description": "Requires Python, FastAPI, RAG pipelines, and ChromaDB experience.",
            },
        )
        self.assertEqual(job_resp.status_code, 201)
        job_id = job_resp.json()["id"]
        self.assertEqual(job_resp.json()["index_status"], "indexed")

        res_resp = self.client.post(
            "/rag/resources",
            json={
                "title": "RAG Best Practices Guide",
                "filename": "rag_guide.md",
                "source_info": "Internal career handbook",
                "content": "Chunk documents by logical sections and verify relevance scores.",
            },
        )
        self.assertEqual(res_resp.status_code, 201)
        self.assertEqual(res_resp.json()["index_status"], "indexed")

        # 6. Index status counts
        status_resp = self.client.get("/rag/index-status")
        self.assertEqual(status_resp.status_code, 200)
        sources = status_resp.json()["sources"]
        self.assertEqual(sources["resumes"]["indexed_documents"], 1)
        self.assertEqual(sources["memories"]["indexed_documents"], 2)
        self.assertEqual(sources["job_descriptions"]["indexed_documents"], 1)
        self.assertEqual(sources["learning_resources"]["indexed_documents"], 1)

        # 7. Relevant search returns grounded hits with page numbers for PDF resumes
        search_resp = self.client.post(
            "/rag/search",
            json={"query": "React TypeScript Node.js projects on resume", "source_types": ["resume"]},
        )
        self.assertEqual(search_resp.status_code, 200)
        hits = search_resp.json()["results"]
        self.assertGreater(len(hits), 0)
        self.assertEqual(hits[0]["source_type"], "resume")
        self.assertEqual(hits[0]["filename"], "sample_resume.pdf")
        self.assertIsNotNone(hits[0]["page_number"])
        self.assertGreaterEqual(hits[0]["relevance_score"], 0.25)

        # 8. Irrelevant query returns no misleading hits
        irrelevant = self.client.post(
            "/rag/search",
            json={"query": "chocolate cake baking recipe 350 degrees oven", "min_relevance": 0.4},
        )
        self.assertEqual(irrelevant.status_code, 200)
        self.assertEqual(irrelevant.json()["total_hits"], 0)

        # 9. Delete indexed source removes its chunks
        del_resp = self.client.delete(f"/rag/index/job_description/{job_id}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertGreater(del_resp.json()["deleted_chunks"], 0)

        status_after = self.client.get("/rag/index-status").json()
        self.assertEqual(status_after["sources"]["job_descriptions"]["indexed_documents"], 0)

    def test_sync_removes_orphans_and_indexes_missing_rows(self) -> None:
        db = self.TestingSessionLocal()
        try:
            # Nothing indexed yet: sync indexes the seeded resume and memories.
            first = self.rag_service.sync_with_database(db)
            self.assertEqual(first["sources_indexed"], 3)
            self.assertEqual(first["orphan_chunks_removed"], 0)

            # Delete a resume row directly, leaving its chunks behind.
            resume = db.query(Resume).first()
            db.delete(resume)
            db.commit()
            second = self.rag_service.sync_with_database(db)
            self.assertGreater(second["orphan_chunks_removed"], 0)
            self.assertEqual(second["sources_indexed"], 0)

            # Already in sync: nothing to do.
            self.assertEqual(
                self.rag_service.sync_with_database(db),
                {"orphan_chunks_removed": 0, "sources_indexed": 0},
            )
        finally:
            db.close()

    def test_persistence_across_restart(self) -> None:
        self.client.post("/rag/index/resumes")
        self.client.post(
            "/rag/jobs",
            json={
                "title": "MLOps Engineer",
                "description": "Docker, Kubernetes, Python, and vector databases.",
            },
        )

        # Simulate a backend restart: a new RAGService over the same database
        self.rag_service.close()
        restarted_rag = RAGService(
            session_factory=self.TestingSessionLocal,
            embedding_service=fake_embeddings(),
            uploads_dir=self.uploads_dir,
        )
        try:
            restarted_retrieval = RetrievalService(restarted_rag).for_user(1)
            hits = restarted_retrieval.search("Docker Kubernetes vector databases")
            self.assertGreater(len(hits), 0)
            self.assertEqual(hits[0].source_type, "job_description")
        finally:
            restarted_rag.close()

    def test_chat_selective_retrieval_and_source_citations(self) -> None:
        self.client.post("/rag/index/resumes")
        self.client.post("/rag/index/memories")

        # 1. Greeting should NOT trigger retrieval
        self.assertFalse(chat_router.should_retrieve("Hello!"))
        self.assertFalse(chat_router.should_retrieve("thanks"))
        self.assertTrue(chat_router.should_retrieve("What skills are in my resume?"))

        self.mock_ai_service.generate.return_value = AIResponse(
            text="Hello! How can I help with your career today?",
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )
        greet_resp = self.client.post("/chat", json={"message": "Hello"})
        self.assertEqual(greet_resp.status_code, 200)
        self.assertFalse(greet_resp.json()["used_rag"])
        self.assertEqual(greet_resp.json()["sources"], [])

        # 2. Career question should retrieve resume chunks and return sources
        self.mock_ai_service.generate.reset_mock()
        self.mock_ai_service.generate.side_effect = [
            AIResponse(
                text="Retrieved Facts: Your resume lists React, TypeScript, and Node.js.",
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            AIResponse(text="[]", provider="gemini", model="gemini-3.5-flash-lite"),
        ]
        rag_chat = self.client.post(
            "/chat",
            json={"message": "What React and Node.js experience is on my resume?"},
        )
        self.assertEqual(rag_chat.status_code, 200)
        body = rag_chat.json()
        self.assertTrue(body["used_rag"])
        self.assertEqual(body["reply"], body["answer"])
        self.assertGreater(len(body["sources"]), 0)
        self.assertEqual(body["sources"][0]["source_type"], "resume")
        self.assertEqual(body["sources"][0]["filename"], "sample_resume.pdf")
        self.assertIsNotNone(body["sources"][0]["page_number"])

        # Confirm prompt passed to AI contained Retrieved Evidence block
        sent_prompt = self.mock_ai_service.generate.call_args_list[0].args[0]
        self.assertIn("Retrieved Evidence from User Knowledge Base", sent_prompt)
        self.assertIn("sample_resume.pdf", sent_prompt)

    def test_rag_chat_falls_back_to_groq_on_gemini_failure(self) -> None:
        self.client.post("/rag/index/resumes")

        mock_gemini = MagicMock()
        mock_gemini.interactions.create.side_effect = TimeoutError("gemini timeout")

        mock_groq_msg = MagicMock()
        mock_groq_msg.content = "Retrieved Facts: Your resume highlights React and TypeScript."
        mock_groq_choice = MagicMock()
        mock_groq_choice.message = mock_groq_msg
        mock_groq_completion = MagicMock()
        mock_groq_completion.choices = [mock_groq_choice]

        mock_groq_extract_msg = MagicMock()
        mock_groq_extract_msg.content = "[]"
        mock_groq_extract_choice = MagicMock()
        mock_groq_extract_choice.message = mock_groq_extract_msg
        mock_groq_extract = MagicMock()
        mock_groq_extract.choices = [mock_groq_extract_choice]

        mock_groq = MagicMock()
        mock_groq.chat.completions.create.side_effect = [
            mock_groq_completion,
            mock_groq_extract,
        ]

        self.app.state.ai_service = AIService(
            providers={
                "gemini": GeminiProvider(client=mock_gemini),
                "groq": GroqProvider(client=mock_groq, model="llama-3.3-70b-versatile"),
            },
            primary_name="gemini",
            fallback_name="groq",
        )

        resp = self.client.post(
            "/chat",
            json={"message": "Which React, TypeScript and JavaScript skills are on my resume?"},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["used_rag"])
        self.assertEqual(body["provider"], "groq")
        self.assertEqual(body["model"], "llama-3.3-70b-versatile")
        self.assertIn("React", body["answer"])
        self.assertGreater(len(body["sources"]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
