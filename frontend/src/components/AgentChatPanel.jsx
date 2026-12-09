import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowRight, ArrowUp, FileText, Loader2, Mic, Paperclip, Square, X } from "lucide-react";
import {
  extractApiError,
  getVoiceLanguages,
  sendAgentChat,
  uploadResumeFile,
} from "../api/veyroApi";
import { startLiveDictation } from "../voice/liveDictation";
import { JobResults } from "./JobCard";
import Markdown from "./Markdown";
import VoiceMeter from "./VoiceMeter";
import { toAssistantMessage } from "../chatMessages";

const MAX_RECORDING_MS = 180000; // the backend also caps one dictation at 3 minutes
const JOB_WORDS = /\b(jobs?|roles?|openings?|vacanc|intern|hiring|positions?|apply)\b/i;

const SUGGESTIONS = [
  "Find jobs that match my resume",
  "Python developer jobs in Bengaluru",
  "Customer support jobs using my Tamil and Malayalam",
  "Show my applications",
]

export default function AgentChatPanel({
  conversationId,
  onConversationStarted,
  messages,
  setMessages,
  profile,
  resumes,
  onResumeUploaded,
  onOpenSettings,
}) {
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [loadingText, setLoadingText] = useState("");
  const [notice, setNotice] = useState("");
  const [uploading, setUploading] = useState(false);
  const [attached, setAttached] = useState(null);
  const [voiceReady, setVoiceReady] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [spokenLanguage, setSpokenLanguage] = useState(null);
  const fileInputRef = useRef(null);
  const dictationRef = useRef(null);
  const dictationResetRef = useRef(null); // starts a fresh message mid-dictation
  const dictationEditRef = useRef(null); // the person typed while the mic was on
  const caretRef = useRef(null); // caret to restore when live words update the box
  const levelsRef = useRef([]); // mic loudness for the meter
  const stopRequestedRef = useRef(false); // stop pressed while the mic was still starting
  const stopTimerRef = useRef(null);
  const textareaRef = useRef(null);
  const bottomRef = useRef(null);
  // The chat on screen now, to drop a late reply if the user moved to another chat.
  const activeConversationRef = useRef(conversationId);
  useEffect(() => {
    activeConversationRef.current = conversationId;
  }, [conversationId]);

  useEffect(() => {
    let active = true;
    getVoiceLanguages()
      .then((data) => active && setVoiceReady(Boolean(data.configured)))
      .catch(() => {});
    return () => {
      active = false;
      clearTimeout(stopTimerRef.current);
      dictationRef.current?.cancel();
    };
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, loading]);

  // Live words changed the box while the person was editing earlier text:
  // put their caret back where it was.
  useLayoutEffect(() => {
    const caret = caretRef.current;
    const el = textareaRef.current;
    if (caret && el) el.setSelectionRange(caret[0], caret[1]);
    caretRef.current = null;
  }, [input]);

  // Grow the box with its text, up to about 8 lines.
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [input]);

  const resumeId = profile?.default_resume_id || resumes[0]?.id || null;
  const hasResume = resumes.length > 0;

  async function handleUpload(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setUploading(true);
    setNotice("");
    try {
      const data = await uploadResumeFile(file);
      setAttached(data.filename);
      await onResumeUploaded?.(data.id);
    } catch (error) {
      setNotice(extractApiError(error, "Resume upload failed."));
    } finally {
      setUploading(false);
    }
  }

  async function startRecording() {
    setNotice("");
    if (!voiceReady) {
      // Re-check: the key may have been added to .env since the page loaded.
      try {
        const data = await getVoiceLanguages();
        if (!data.configured) {
          setNotice("Voice needs a Sarvam AI key. Open Settings to see how to add it.");
          return;
        }
        setVoiceReady(true);
      } catch {
        setNotice("Couldn't reach the backend to start voice input.");
        return;
      }
    }
    if (!navigator.mediaDevices?.getUserMedia || typeof AudioWorkletNode === "undefined") {
      setNotice("This browser can't record audio.");
      return;
    }

    // Text typed before the mic started stays; each spoken sentence (by its
    // utterance number) shows live and is replaced by its final, punctuated form.
    let before = input.trim();
    const turns = new Map();
    const sentTurns = new Set(); // sentences already sent, or kept as the person edited them
    const finishedTurns = new Set(); // sentences whose final text has arrived
    let heardAnything = false;
    // Sending while the mic is on: what was said so far went with that message,
    // so the next words start a new one instead of bringing the old text back.
    dictationResetRef.current = () => {
      before = "";
      turns.forEach((_, k) => sentTurns.add(k));
      turns.clear();
    };
    const liveText = () =>
      [...turns.keys()]
        .sort((a, b) => a - b)
        .map((k) => turns.get(k))
        .filter(Boolean)
        .join(" ");
    // Typing while the mic is on: finished sentences become ordinary text the
    // person can edit; the sentence still being spoken keeps updating at the
    // end, unless they edited that part too (then it stays as they typed it).
    dictationEditRef.current = (value) => {
      for (const k of [...turns.keys()]) {
        if (finishedTurns.has(k)) {
          turns.delete(k);
          sentTurns.add(k);
        }
      }
      const live = liveText();
      if (live && value.trimEnd().endsWith(live)) {
        before = value.trimEnd().slice(0, -live.length).trim();
      } else {
        before = value.trim();
        turns.forEach((_, k) => sentTurns.add(k));
        turns.clear();
      }
    };
    const render = () => {
      const el = textareaRef.current;
      // Keep the caret where the person is typing, unless it is at the very end.
      if (el && document.activeElement === el && el.selectionEnd < el.value.length) {
        caretRef.current = [el.selectionStart, el.selectionEnd];
      }
      setInput([before, liveText()].filter(Boolean).join(" "));
    };

    levelsRef.current = [];
    stopRequestedRef.current = false;
    setRecording(true);
    try {
      dictationRef.current = await startLiveDictation({
        onEvent: (data) => {
          if (data.event === "error") {
            setNotice(data.message || "Dictation failed.");
            return;
          }
          if (sentTurns.has(data.utterance_idx)) return;
          if (typeof data.text === "string" && data.utterance_idx !== undefined) {
            turns.set(data.utterance_idx, data.text.trim());
            if (data.event === "dictation.final") finishedTurns.add(data.utterance_idx);
            if (data.text.trim()) heardAnything = true;
            render();
          }
          if (data.language_code) {
            setSpokenLanguage(data.language_code === "en-IN" ? null : data.language_code);
          }
        },
        onLevel: (level) => levelsRef.current.push(level),
        onDone: () => {
          clearTimeout(stopTimerRef.current);
          dictationRef.current = null;
          dictationResetRef.current = null;
          dictationEditRef.current = null;
          setRecording(false);
          setTranscribing(false);
          if (!heardAnything) {
            setNotice((prev) => prev || "I didn't catch that. Try again a little closer to the mic.");
          }
          textareaRef.current?.focus();
        },
      });
      stopTimerRef.current = setTimeout(stopRecording, MAX_RECORDING_MS);
      if (stopRequestedRef.current) stopRecording();
    } catch {
      setRecording(false);
      setNotice("Microphone access is blocked. Allow it in the browser's address bar to dictate.");
    }
  }

  function stopRecording() {
    clearTimeout(stopTimerRef.current);
    if (!dictationRef.current) {
      stopRequestedRef.current = true;
      return;
    }
    setRecording(false);
    setTranscribing(true); // the last words are still on their way
    dictationRef.current.stop();
  }

  async function handleSend(text = input) {
    const question = text.trim();
    if (!question || loading) return;

    setNotice("");
    const attachment = attached;
    setMessages((prev) => [...prev, { role: "user", content: question, attachment }]);
    setInput("");
    // Sending ends the dictation: the mic turns off, and the next message
    // starts only when the person presses the mic again.
    dictationResetRef.current?.();
    clearTimeout(stopTimerRef.current);
    dictationRef.current?.cancel();
    setAttached(null);
    setLoading(true);
    setLoadingText(
      JOB_WORDS.test(question)
        ? "Searching job sites and scoring each job for you. This takes about 20 seconds..."
        : "Thinking..."
    );
    const language = spokenLanguage;
    setSpokenLanguage(null);
    const startedIn = conversationId;
    // True while the user is still looking at the chat this message was sent in.
    const stillHere = () => activeConversationRef.current === startedIn;

    try {
      const data = await sendAgentChat({
        message: question,
        attachment_name: attachment || null,
        conversation_id: conversationId,
        resume_id: resumeId ? Number(resumeId) : null,
        max_steps: 5,
        use_rag: true,
        language,
      });
      if (!stillHere()) return; // saved on the server; shows when that chat is opened
      if (data.conversation_id && data.conversation_id !== startedIn) {
        activeConversationRef.current = data.conversation_id;
        onConversationStarted?.(data.conversation_id);
      }
      setMessages((prev) => [...prev, toAssistantMessage(data)]);
    } catch (error) {
      if (!stillHere()) return;
      const data = error?.response?.data;
      if (data?.conversation_id && data.conversation_id !== startedIn) {
        activeConversationRef.current = data.conversation_id;
        onConversationStarted?.(data.conversation_id);
      }
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: extractApiError(error, "I couldn't reach the Veyro backend. Is it running?"),
          success: false,
        },
      ]);
    } finally {
      setLoading(false);
    }
  }

  const resumeName = resumes.find((r) => String(r.id) === String(resumeId))?.filename;
  const placeholder = recording
    ? "Listening. Speak in any language, then press stop."
    : transcribing
      ? "Finishing the last words..."
      : "Ask in any language, type or press the mic";

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <section className="flex-1 overflow-y-auto">
        <div className="w-full max-w-[760px] px-6 py-8">
          {messages.length === 0 ? (
            <div className="flex flex-col gap-6 pt-6">
              <div className="flex flex-col gap-1">
                <h1 className="font-display text-display">What are you looking for?</h1>
                <p className="text-ink-secondary">
                  Ask in English, Hindi, Tamil, Malayalam or any Indian language. Veyro searches live job
                  sites and scores each job against your resume.
                </p>
              </div>
              <div className="flex flex-col border-t border-hairline">
                {SUGGESTIONS.map((text) => (
                  <button
                    key={text}
                    type="button"
                    onClick={() => handleSend(text)}
                    className="flex w-full items-center justify-between gap-4 border-b border-hairline px-2 py-4 text-left transition-colors duration-150 hover:bg-surface-subtle"
                  >
                    <span>{text}</span>
                    <ArrowRight size={16} strokeWidth={1.5} className="shrink-0 text-ink-secondary" />
                  </button>
                ))}
              </div>
              <p className="flex flex-wrap items-center gap-1 px-2 font-mono text-label text-ink-secondary">
                {hasResume ? (
                  <>
                    <span>Resume: {resumeName || "saved"}</span>
                    <span>·</span>
                    <button
                      type="button"
                      onClick={() => fileInputRef.current?.click()}
                      className="font-sans font-medium text-primary hover:underline"
                    >
                      Change
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="font-sans font-medium text-primary hover:underline"
                  >
                    Attach your resume (PDF) to get scored matches
                  </button>
                )}
              </p>
            </div>
          ) : (
            <div className="flex flex-col gap-6">
              {messages.map((message, index) =>
                message.role === "user" ? (
                  <div key={index} className="flex flex-col items-end gap-1">
                    {message.attachment && (
                      <div className="inline-flex max-w-[80%] items-center gap-2 rounded-control border border-hairline bg-surface px-2 py-1">
                        <FileText size={16} strokeWidth={1.5} className="shrink-0 text-primary" />
                        <span className="flex min-w-0 flex-col">
                          <span className="truncate font-mono text-label">{message.attachment}</span>
                          <span className="text-label text-ink-secondary">Saved as your resume</span>
                        </span>
                      </div>
                    )}
                    <div className="max-w-[80%] whitespace-pre-wrap rounded-card border border-hairline bg-primary-tint px-4 py-2">
                      {message.content}
                    </div>
                  </div>
                ) : (
                  <div key={index} className={message.success === false ? "text-rejected" : ""}>
                    <Markdown>{message.content}</Markdown>
                    {message.translationError && (
                      <p className="mt-1 text-small text-on-waiting">Shown in English because translation failed.</p>
                    )}
                    {message.jobResults && (
                      <JobResults results={message.jobResults} resumeId={message.resumeIdUsed || resumeId} />
                    )}
                  </div>
                )
              )}

              {loading && (
                <div className="flex flex-col gap-2">
                  <p className="text-small text-ink-secondary">{loadingText}</p>
                  <div className="h-0.5 w-64 overflow-hidden rounded-full bg-hairline">
                    <div className="h-full w-1/3 animate-[progress_1.4s_ease-in-out_infinite] bg-primary" />
                  </div>
                </div>
              )}
              <div ref={bottomRef} />
            </div>
          )}
        </div>
      </section>

      <div className="w-full max-w-[760px] px-6 pb-4">
        {notice && (
          <div className="mb-2 flex items-start justify-between gap-3 rounded-control border border-hairline bg-waiting-surface px-3 py-2 text-small text-on-waiting">
            <span>
              {notice}
              {notice.includes("Settings") && (
                <button type="button" onClick={onOpenSettings} className="ml-2 font-medium underline">
                  Open Settings
                </button>
              )}
            </span>
            <button type="button" onClick={() => setNotice("")} aria-label="Dismiss">
              <X size={14} strokeWidth={1.5} />
            </button>
          </div>
        )}

        <div className="flex flex-col gap-2 rounded-card border border-hairline bg-surface p-2 transition-colors duration-150 focus-within:border-primary">
          {(attached || uploading) && (
            <div className="inline-flex w-fit items-center gap-2 rounded-control border border-hairline bg-paper px-2 py-1">
              <FileText size={14} strokeWidth={1.5} className="text-primary" />
              <span className="font-mono text-label">
                {uploading ? "Uploading resume..." : attached}
              </span>
              {!uploading && <span className="text-label text-ink-secondary">Saved as your resume</span>}
            </div>
          )}
          <textarea
            ref={textareaRef}
            rows={2}
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              dictationEditRef.current?.(e.target.value);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                handleSend();
              }
            }}
            aria-label="Message"
            placeholder={placeholder}
            className="block max-h-[200px] w-full resize-none bg-transparent p-1 outline-none placeholder:text-ink-secondary"
          />
          <div className="flex items-center justify-between gap-2 border-t border-hairline pt-2">
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
              className="inline-flex items-center gap-1.5 rounded-control border border-hairline bg-paper px-2 py-1 text-label font-medium transition-colors duration-150 hover:bg-surface-subtle disabled:opacity-50"
            >
              <Paperclip size={14} strokeWidth={1.5} />
              Attach resume (PDF)
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,application/pdf"
              onChange={handleUpload}
              className="hidden"
            />

            <div className="flex items-center gap-1.5">
              {(recording || transcribing) && <VoiceMeter levelsRef={levelsRef} />}
              <button
                type="button"
                onClick={recording ? stopRecording : startRecording}
                disabled={transcribing || (loading && !recording)}
                title={recording ? "Stop dictating" : "Dictate in English or any Indian language"}
                className={`inline-flex h-8 w-8 items-center justify-center rounded-control border transition-colors duration-150 disabled:opacity-40 ${
                  recording
                    ? "border-rejected bg-rejected-surface text-rejected"
                    : "border-hairline bg-surface text-ink-secondary hover:bg-surface-subtle hover:text-ink"
                }`}
                aria-label={recording ? "Stop dictating" : "Dictate"}
              >
                {transcribing ? (
                  <Loader2 size={16} strokeWidth={1.5} className="animate-spin" />
                ) : recording ? (
                  <Square size={14} strokeWidth={1.5} />
                ) : (
                  <Mic size={16} strokeWidth={1.5} />
                )}
              </button>
              <button
                type="button"
                onClick={() => handleSend()}
                disabled={!input.trim() || loading}
                className="inline-flex h-8 w-8 items-center justify-center rounded-control border border-primary bg-primary text-white transition-colors duration-150 hover:bg-primary-hover disabled:opacity-40"
                aria-label="Send"
              >
                <ArrowUp size={16} strokeWidth={1.5} />
              </button>
            </div>
          </div>
        </div>
        <p className="mt-1.5 px-1 text-label text-ink-secondary">
          Scores can be wrong. Check the job page before applying.
        </p>
      </div>
    </div>
  );
}
