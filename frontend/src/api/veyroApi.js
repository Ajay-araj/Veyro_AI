import axios from "axios";
import { getAccessToken, signOut } from "../auth/supabase";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 60000,
});

// Send the signed-in user's token with every request.
apiClient.interceptors.request.use(async (config) => {
  const token = await getAccessToken();
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

// A 401 means the session is gone (expired or revoked): back to the sign-in screen.
apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error?.response?.status === 401) signOut();
    return Promise.reject(error);
  }
);

export function extractApiError(error, fallback = "Request failed. Please try again.") {
  if (error?.response?.data) {
    const data = error.response.data;
    if (typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
    if (typeof data.answer === "string" && data.answer.trim()) {
      return data.answer;
    }
    if (typeof data.message === "string" && data.message.trim()) {
      return data.message;
    }
  }
  if (error?.code === "ECONNABORTED") {
    return "The request timed out. Please check if the backend is busy and retry.";
  }
  if (error?.message) {
    return error.message;
  }
  return fallback;
}

// Health & Agent
export async function getHealth() {
  const { data } = await apiClient.get("/health");
  return data;
}

export async function getAgentTools() {
  const { data } = await apiClient.get("/agent/tools");
  return data.tools || [];
}

export async function sendAgentChat(payload) {
  // The backend stops an agent run after AGENT_TIME_BUDGET_SECONDS (60 s by
  // default) plus at most one in-flight AI call, so wait longer than that.
  const { data } = await apiClient.post("/agent/chat", payload, { timeout: 150000 });
  return data;
}

export async function sendRagChat(message, { resumeId = null, history = [] } = {}) {
  const { data } = await apiClient.post("/chat", { message, resume_id: resumeId, history });
  return data;
}

// Resumes & Structured Resume Analysis
export async function listResumes() {
  const { data } = await apiClient.get("/resumes");
  return data;
}

export async function uploadResumeFile(file) {
  const formData = new FormData();
  formData.append("file", file);
  const { data } = await apiClient.post("/upload-resume", formData);
  return data;
}

export async function deleteResume(resumeId) {
  const { data } = await apiClient.delete(`/resumes/${resumeId}`);
  return data;
}

export async function analyzeResumeStructured(payload) {
  const { data } = await apiClient.post("/tools/resume-analysis", payload);
  return data;
}

export async function analyzeResumeLegacy(resumeId) {
  const { data } = await apiClient.post(`/analyze-resume/${resumeId}`);
  return data;
}

// Career Tools (Phase 3)
export async function analyzeJobDescription(payload) {
  const { data } = await apiClient.post("/tools/job-analysis", payload);
  return data;
}

export async function matchResumeToJob(payload) {
  const { data } = await apiClient.post("/tools/job-match", payload);
  return data;
}

export async function analyzeSkillGaps(payload) {
  const { data } = await apiClient.post("/tools/skill-gap", payload);
  return data;
}

export async function generateCareerRoadmap(payload) {
  const { data } = await apiClient.post("/tools/career-roadmap", payload);
  return data;
}

export async function prepareInterview(payload) {
  const { data } = await apiClient.post("/tools/interview-prep", payload);
  return data;
}

// Job Discovery & Recommendations (Phase 5)
export async function getJobSources() {
  const { data } = await apiClient.get("/jobs/sources");
  return data;
}

export async function searchJobs(payload) {
  const { data } = await apiClient.post("/jobs/search", payload);
  return data;
}

export async function recommendJobs(payload) {
  const { data } = await apiClient.post("/jobs/recommendations", payload);
  return data;
}

export async function getDiscoveredJob(jobId) {
  const { data } = await apiClient.get(`/jobs/${jobId}`);
  return data;
}

// Memories & RAG (Phases 1 & 2)
export async function listMemories() {
  const { data } = await apiClient.get("/memory");
  return data;
}

export async function createMemory(category, memory) {
  const { data } = await apiClient.post("/memory", { category, memory });
  return data;
}

export async function deleteMemoryItem(memoryId) {
  const { data } = await apiClient.delete(`/memory/${memoryId}`);
  return data;
}

export async function getRagIndexStatus() {
  const { data } = await apiClient.get("/rag/index-status");
  return data;
}

export async function indexResumesForRag() {
  const { data } = await apiClient.post("/rag/index/resumes");
  return data;
}

export async function indexMemoriesForRag() {
  const { data } = await apiClient.post("/rag/index/memories");
  return data;
}

export async function listSavedJobs() {
  const { data } = await apiClient.get("/rag/jobs");
  return data;
}

export async function saveAndIndexJob(payload) {
  const { data } = await apiClient.post("/rag/jobs", payload);
  return data;
}

export async function listSavedResources() {
  const { data } = await apiClient.get("/rag/resources");
  return data;
}

export async function saveAndIndexResource(payload) {
  const { data } = await apiClient.post("/rag/resources", payload);
  return data;
}

export async function searchRag(payload) {
  const { data } = await apiClient.post("/rag/search", payload);
  return data;
}

// Apply assistant
export async function draftApplication(payload) {
  // The full kit is several AI-written pieces; give it longer than normal requests.
  const { data } = await apiClient.post("/applications/draft", payload, { timeout: 120000 });
  return data;
}

export async function recordApplication(payload) {
  const { data } = await apiClient.post("/applications", payload);
  return data;
}

export async function listApplications() {
  const { data } = await apiClient.get("/applications");
  return data;
}

export async function updateApplication(id, payload) {
  const { data } = await apiClient.patch(`/applications/${id}`, payload);
  return data;
}

// Voice & languages (Sarvam AI)
export async function getVoiceLanguages() {
  const { data } = await apiClient.get("/voice/languages");
  return data;
}

export async function transcribeSpeech(blob, language) {
  const formData = new FormData();
  formData.append("file", blob, "speech.webm");
  if (language) formData.append("language", language);
  const { data } = await apiClient.post("/voice/transcribe", formData);
  return data;
}

// Profile, settings and chat history
export async function getProfile() {
  const { data } = await apiClient.get("/profile");
  return data;
}

export async function saveProfile(payload) {
  const { data } = await apiClient.put("/profile", payload);
  return data;
}

export async function getSettingsStatus() {
  const { data } = await apiClient.get("/settings/status");
  return data;
}

export async function listConversations() {
  const { data } = await apiClient.get("/conversations");
  return data;
}

export async function getConversation(id) {
  const { data } = await apiClient.get(`/conversations/${id}`);
  return data;
}

export async function renameConversation(id, title) {
  const { data } = await apiClient.patch(`/conversations/${id}`, { title });
  return data;
}

export async function deleteConversation(id) {
  await apiClient.delete(`/conversations/${id}`);
}

/** The original PDF of a stored resume: { blob, filename }. */
export async function getResumeFile(resumeId) {
  const response = await apiClient.get(`/resumes/${resumeId}/file`, { responseType: "blob" });
  const disposition = response.headers?.["content-disposition"] || "";
  const match = disposition.match(/filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i);
  const filename = match ? decodeURIComponent(match[1] || match[2]) : "Resume.pdf";
  return { blob: response.data, filename };
}

export async function getDemoJobs() {
  const { data } = await apiClient.get("/demo/jobs");
  return data;
}

export async function seedDemoApplications() {
  const { data } = await apiClient.post("/demo/seed");
  return data;
}

export async function clearDemoData() {
  const { data } = await apiClient.delete("/demo");
  return data;
}

export async function listMessages() {
  const { data } = await apiClient.get("/messages");
  return data;
}

export async function getUnreadCount() {
  const { data } = await apiClient.get("/messages/unread-count");
  return data.unread || 0;
}

export async function markMessageRead(id) {
  const { data } = await apiClient.post(`/messages/${id}/read`);
  return data;
}

/** Keep a copy, in Messages, of an email the user sent from their Gmail. */
export async function recordSentMessage(payload) {
  const { data } = await apiClient.post("/messages/sent", payload);
  return data;
}

export async function getSupportInfo() {
  const { data } = await apiClient.get("/support");
  return data;
}

export async function sendSupportRequest(payload) {
  const { data } = await apiClient.post("/support", payload);
  return data;
}

/** Just the application email for a job (quick; falls back to a plain letter). */
export async function writeApplicationLetter(payload) {
  const { data } = await apiClient.post("/applications/letter", payload, { timeout: 90000 });
  return data;
}

/** The company's email for an application: { email, source, website, suggestions }. */
export async function findCompanyContact(jobId) {
  const { data } = await apiClient.get(`/applications/contact/${jobId}`, { timeout: 60000 });
  return data;
}

/** Keep the first `keep` messages of a chat and drop the rest (an earlier prompt was edited). */
export async function truncateConversation(conversationId, keep) {
  const { data } = await apiClient.post(`/conversations/${conversationId}/truncate`, null, { params: { keep } });
  return data;
}

/** Send the application from Veyro's Gmail with the resume attached (works for everyone). */
export async function sendApplicationEmail(payload) {
  const { data } = await apiClient.post("/applications/send-email", payload, { timeout: 60000 });
  return data;
}
