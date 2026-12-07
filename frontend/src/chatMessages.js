/** Turns a stored or live API reply into the shape the message list draws. */
export function toAssistantMessage(data) {
  return {
    role: "assistant",
    content: data.answer || data.content || "No response received.",
    contentEnglish: data.answer_english || data.content_english || null,
    jobResults: data.job_results || null,
    translationError: data.translation_error || null,
    resumeIdUsed: data.resume_id_used || null,
    success: data.success !== false,
  };
}
