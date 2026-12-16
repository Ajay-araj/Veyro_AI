import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ArrowUp,
  Check,
  Copy,
  FileText,
  Loader2,
  Mic,
  Paperclip,
  Pencil,
  Square,
  X,
} from "lucide-react";
import {
  extractApiError,
  getVoiceLanguages,
  sendAgentChat,
  truncateConversation,
  uploadResumeFile,
} from "../api/veyroApi";
import { startLiveDictation } from "../voice/liveDictation";
import { JobResults } from "./JobCard";
import ThinkingPill from "./ThinkingPill";
import Markdown from "./Markdown";
import VoiceMeter from "./VoiceMeter";
import { toAssistantMessage } from "../chatMessages";

const MAX_RECORDING_MS = 180000; // the backend also caps one dictation at 3 minutes

/** "Copy" that turns into "Copied" for a moment. */
function CopyText({ text, className = "" }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        } catch {
          // Clipboard blocked; the text can still be selected by hand.
        }
      }}
      className={`inline-flex items-center gap-1 rounded-control px-1.5 py-0.5 text-label text-ink-secondary transition-colors duration-150 hover:text-ink ${className}`}
      aria-label="Copy message"
    >
      {copied ? <Check size={12} strokeWidth={1.5} /> : <Copy size={12} strokeWidth={1.5} />}
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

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
  // Editing an earlier prompt: which message, and its new text.
  const [editIndex, setEditIndex] = useState(null);
  const [editText, setEditText] = useState("");
  const [loading, setLoading] = useState(false);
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
  const lastQuestionRef = useRef(null);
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
    // While working, show the progress at the bottom. Once the answer is in, start
    // at the question, so the first (best) jobs are on screen and the rest is below.
    if (loading || !lastQuestionRef.current) {
      bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    } else {
      lastQuestionRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
    }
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
  const lastQuestionIndex = messages.findLastIndex((m) => m.role === "user");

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

  /** Replace an earlier prompt: drop it and everything after it, then send the new text. */
  async function resendEdited(index) {
    const text = editText.trim();
    if (!text || loading) return;
    setEditIndex(null);
    if (conversationId) {
      const keep = messages.slice(0, index).filter((m) => !m.local).length;
      try {
        await truncateConversation(conversationId, keep);
      } catch (error) {
        setNotice(extractApiError(error, "Couldn't update the saved chat; the edit shows here only."));
      }
    }
    setMessages((prev) => prev.slice(0, index));
    handleSend(text);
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
    // The language spoken last counts only if the message is still in that
    // language's script; English typed over it gets an English reply.
    const language = /[\u0900-\u0DFF]/.test(question) ? spokenLanguage : null;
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
          local: true,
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

  const empty = messages.length === 0;

  const noticeBox = notice && (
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
  );

  const chip =
    "prompt-chip inline-flex h-9 min-w-0 items-center gap-1.5 rounded-full border border-[#2e3038] bg-[#1b1c21] px-3.5 text-small font-semibold text-ink transition-colors duration-150 hover:border-[#3d4658] hover:bg-[#21232a] disabled:opacity-50";

  // The prompt box: the same on the start screen and at the bottom of a chat.
  // While a reply loads, a beam of blue light circles it (prompt-box is-loading).
  const composer = (
    <div
      className={`prompt-box flex flex-col gap-3 rounded-[18px] border border-[#2a2b31] bg-[#141416] p-4 shadow-float transition-colors duration-150 focus-within:border-[#3b4a66] ${
        loading ? "is-loading" : ""
      }`}
    >
      {(attached || uploading) && (
        <div className="inline-flex w-fit items-center gap-2 rounded-full border border-hairline bg-paper px-3 py-1">
          <FileText size={14} strokeWidth={1.5} className="text-glow" />
          <span className="font-mono text-label">{uploading ? "Uploading resume..." : attached}</span>
          {!uploading && <span className="text-label text-ink-secondary">Saved as your resume</span>}
        </div>
      )}
      <textarea
        ref={textareaRef}
        rows={empty ? 2 : 1}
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
        placeholder={loading ? "Veyro is working on it…" : placeholder}
        className="block max-h-[200px] w-full resize-none bg-transparent px-1 text-[15px] outline-none placeholder:text-[#6f7179]"
      />
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
            className="prompt-chip inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#2e3038] bg-[#1b1c21] text-ink-secondary transition-colors duration-150 hover:border-[#3d4658] hover:text-ink disabled:opacity-50"
            aria-label="Attach resume (PDF)"
            title="Attach resume (PDF)"
          >
            <Paperclip size={16} strokeWidth={1.75} />
          </button>
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className={chip}
            title={hasResume ? "Change resume" : "Attach your resume (PDF)"}
          >
            <FileText size={14} strokeWidth={1.75} className="shrink-0 text-glow" />
            <span className="max-w-[180px] truncate">{hasResume ? resumeName || "Resume" : "Resume"}</span>
          </button>
          <button
            type="button"
            onClick={recording ? stopRecording : startRecording}
            disabled={transcribing || (loading && !recording)}
            title={recording ? "Stop dictating" : "Dictate in English or any Indian language"}
            className={`${chip} ${recording ? "!border-rejected/60 !text-rejected" : ""}`}
            aria-label={recording ? "Stop dictating" : "Dictate"}
          >
            {transcribing ? (
              <Loader2 size={14} strokeWidth={1.75} className="animate-spin" />
            ) : recording ? (
              <Square size={13} strokeWidth={1.75} />
            ) : (
              <Mic size={14} strokeWidth={1.75} />
            )}
            {recording ? "Stop" : "Speak"}
          </button>
          {(recording || transcribing) && <VoiceMeter levelsRef={levelsRef} />}
          <input ref={fileInputRef} type="file" accept=".pdf,application/pdf" onChange={handleUpload} className="hidden" />
        </div>

        <div className="flex shrink-0 items-center gap-3">
          <span className="hidden text-label text-[#7b7e88] sm:inline">{loading ? "Working…" : "Enter to send"}</span>
          <button
            type="button"
            onClick={() => handleSend()}
            disabled={!input.trim() || loading}
            className="send-ring inline-flex h-9 w-9 items-center justify-center rounded-full bg-[#1c1d22] text-white transition-transform duration-150 hover:scale-105 disabled:text-[#7b7e88] disabled:hover:scale-100"
            aria-label="Send"
          >
            {loading ? <Loader2 size={16} strokeWidth={2} className="animate-spin" /> : <ArrowUp size={16} strokeWidth={2} />}
          </button>
        </div>
      </div>
    </div>
  );

  if (empty) {
    return (
      <div className="horizon-sky relative flex min-h-0 flex-1 flex-col overflow-hidden">
        <div className="horizon-arc" aria-hidden="true" />
        {/* Heading and prompt box together, in the middle of the screen. */}
        <section className="relative z-10 flex flex-1 flex-col items-center justify-center overflow-y-auto px-6 pb-[10vh] pt-6">
          <h1 className="text-center text-[42px] font-medium leading-[1.08] tracking-[-0.04em] sm:text-[58px]">
            Find your next <span className="text-gradient-blue">opportunity</span>
          </h1>
          <p className="mt-4 max-w-[600px] text-center text-[17px] leading-relaxed text-ink-secondary">
            Live jobs from across India, matched to your resume and ready to apply in one click. Just ask, in any
            language.
          </p>
          <div className="mt-9 w-full max-w-[680px]">
            {noticeBox}
            {composer}
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <section className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-[760px] px-6 pb-8 pt-16">
          <div className="flex flex-col gap-6">
              {messages.map((message, index) =>
                message.role === "user" ? (
                  <div
                    key={index}
                    ref={index === lastQuestionIndex ? lastQuestionRef : null}
                    className="flex scroll-mt-16 flex-col items-end gap-1"
                  >
                    {message.attachment && (
                      <div className="inline-flex max-w-[80%] items-center gap-2 rounded-control border border-hairline bg-surface px-2 py-1">
                        <FileText size={16} strokeWidth={1.5} className="shrink-0 text-primary" />
                        <span className="flex min-w-0 flex-col">
                          <span className="truncate font-mono text-label">{message.attachment}</span>
                          <span className="text-label text-ink-secondary">Saved as your resume</span>
                        </span>
                      </div>
                    )}
                    {editIndex === index ? (
                      <div className="flex w-full max-w-[80%] flex-col gap-2 rounded-card border border-primary bg-surface p-2">
                        <textarea
                          autoFocus
                          value={editText}
                          onChange={(e) => setEditText(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" && !e.shiftKey) {
                              e.preventDefault();
                              resendEdited(index);
                            }
                            if (e.key === "Escape") setEditIndex(null);
                          }}
                          rows={Math.min(8, Math.max(2, editText.split("\n").length))}
                          aria-label="Edit your message"
                          className="w-full resize-none bg-transparent p-1 outline-none"
                        />
                        <div className="flex justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => setEditIndex(null)}
                            className="rounded-control px-3 py-1 text-small font-medium text-ink-secondary hover:text-ink"
                          >
                            Cancel
                          </button>
                          <button
                            type="button"
                            onClick={() => resendEdited(index)}
                            disabled={!editText.trim() || loading}
                            className="rounded-control border border-primary bg-primary px-3 py-1 text-small font-medium text-white hover:bg-primary-hover disabled:opacity-40"
                          >
                            Save & send
                          </button>
                        </div>
                        <p className="px-1 text-label text-ink-secondary">The replies after this message will be replaced.</p>
                      </div>
                    ) : (
                      <div className="group flex max-w-[80%] flex-col items-end gap-1">
                        <div className="whitespace-pre-wrap rounded-card border border-hairline bg-primary-tint px-4 py-2">
                          {message.content}
                        </div>
                        <div className="flex items-center gap-1 opacity-0 transition-opacity duration-150 focus-within:opacity-100 group-hover:opacity-100">
                          <CopyText text={message.content} />
                          {!loading && (
                            <button
                              type="button"
                              onClick={() => {
                                setEditIndex(index);
                                setEditText(message.content);
                              }}
                              className="inline-flex items-center gap-1 rounded-control px-1.5 py-0.5 text-label text-ink-secondary hover:text-ink"
                              aria-label="Edit this message"
                            >
                              <Pencil size={12} strokeWidth={1.5} /> Edit
                            </button>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                ) : (
                  <div key={index} className={message.success === false ? "text-rejected" : ""}>
                    <Markdown>{message.content}</Markdown>
                    {message.content && <CopyText text={message.content} className="-ml-1.5 mt-1" />}
                    {message.translationError && (
                      <p className="mt-1 text-small text-on-waiting">Shown in English because translation failed.</p>
                    )}
                    {message.jobResults && (
                      <JobResults results={message.jobResults} resumeId={message.resumeIdUsed || resumeId} />
                    )}
                  </div>
                )
              )}

              {loading && <ThinkingPill />}
              <div ref={bottomRef} />
          </div>
        </div>
      </section>

      <div className="mx-auto w-full max-w-[760px] px-6 pb-4">
        {noticeBox}
        {composer}
        <p className="mt-1.5 px-1 text-label text-ink-secondary">Scores can be wrong. Check the job page before applying.</p>
      </div>
    </div>
  );
}
