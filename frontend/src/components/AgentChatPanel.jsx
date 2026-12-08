import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ArrowUp,
  BriefcaseBusiness,
  ClipboardList,
  FileText,
  GraduationCap,
  Loader2,
  Mic,
  Paperclip,
  Sparkles,
  Square,
  X,
} from "lucide-react";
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
  {
    icon: BriefcaseBusiness,
    title: "Find jobs for me",
    prompt: "Find jobs that match my resume and are worth applying to.",
  },
  {
    icon: Sparkles,
    title: "Python developer jobs in Bangalore",
    prompt: "Find Python developer jobs in Bangalore matching my resume.",
  },
  {
    icon: GraduationCap,
    title: "Internships",
    prompt: "Find internships that fit my resume.",
  },
  {
    icon: ClipboardList,
    title: "My applications",
    prompt: "Show my job applications and their status.",
  },
];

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

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <section className="flex-1 overflow-y-auto px-4 py-6">
        {messages.length === 0 ? (
          <div className="mx-auto flex h-full max-w-2xl flex-col justify-center">
            <h2 className="text-center text-3xl font-semibold tracking-tight md:text-4xl">
              {profile?.name ? `Hi ${profile.name.split(" ")[0]}, l` : "L"}et's find your next job.
            </h2>
            <p className="mx-auto mt-3 max-w-lg text-center text-sm leading-6 text-gray-400">
              Veyro scans job sites, scores every job out of 5 against your resume, skips the
              ones not worth your time, and prepares your application for the rest.
            </p>
            {!hasResume && (
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="mx-auto mt-6 inline-flex items-center gap-2 rounded-xl border border-blue-500/40 bg-blue-500/10 px-4 py-2 text-sm text-blue-200 hover:bg-blue-500/20"
              >
                <FileText size={16} />
                Start by attaching your resume (PDF)
              </button>
            )}
            <div className="mt-8 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {SUGGESTIONS.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.title}
                    type="button"
                    onClick={() => handleSend(item.prompt)}
                    className="flex items-center gap-3 rounded-xl border border-white/10 bg-[#0f1523] px-4 py-3 text-left text-sm text-gray-200 transition hover:border-blue-500/50"
                  >
                    <Icon size={18} className="shrink-0 text-blue-400" />
                    {item.title}
                  </button>
                );
              })}
            </div>
          </div>
        ) : (
          <div className="mx-auto max-w-3xl space-y-6 pb-4">
            {messages.map((message, index) =>
              message.role === "user" ? (
                <div key={index} className="flex flex-col items-end gap-1.5">
                  {message.attachment && (
                    <div className="inline-flex max-w-[80%] items-center gap-2 rounded-xl border border-white/10 bg-[#111827] px-3 py-2 text-xs text-gray-200">
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-red-500/15 text-red-300">
                        <FileText size={15} />
                      </span>
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{message.attachment}</span>
                        <span className="text-[11px] text-gray-400">PDF · saved as your resume</span>
                      </span>
                    </div>
                  )}
                  <div className="max-w-[80%] whitespace-pre-wrap rounded-2xl bg-blue-600 px-4 py-2.5 text-sm text-white">
                    {message.content}
                  </div>
                </div>
              ) : (
                <div key={index} className="flex gap-3">
                  <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-blue-600/20 text-blue-400">
                    <Sparkles size={15} />
                  </div>
                  <div className={`min-w-0 flex-1 ${message.success === false ? "text-red-200" : ""}`}>
                    <Markdown>{message.content}</Markdown>
                    {message.translationError && (
                      <p className="mt-1 text-xs text-yellow-300">
                        Shown in English because translation failed.
                      </p>
                    )}
                    {message.jobResults && (
                      <JobResults
                        results={message.jobResults}
                        resumeId={message.resumeIdUsed || resumeId}
                      />
                    )}
                  </div>
                </div>
              )
            )}

            {loading && (
              <div className="flex items-center gap-3 text-sm text-gray-400">
                <Loader2 size={16} className="animate-spin text-blue-400" />
                {loadingText}
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        )}
      </section>

      <div className="px-4 pb-4">
        <div className="mx-auto max-w-3xl">
          {notice && (
            <div className="mb-2 flex items-start justify-between gap-3 rounded-xl border border-yellow-500/30 bg-yellow-500/10 px-3 py-2 text-xs text-yellow-200">
              <span>
                {notice}
                {notice.includes("Settings") && (
                  <button type="button" onClick={onOpenSettings} className="ml-2 underline">
                    Open Settings
                  </button>
                )}
              </span>
              <button type="button" onClick={() => setNotice("")} aria-label="Dismiss">
                <X size={14} />
              </button>
            </div>
          )}

          <div className="rounded-2xl border border-white/10 bg-[#0f1523] p-2 shadow-xl focus-within:border-blue-500/60">
            {(attached || uploading) && (
              <div className="mb-1 ml-1 inline-flex items-center gap-1.5 rounded-lg bg-white/5 px-2.5 py-1 text-xs text-gray-300">
                <FileText size={13} className="text-blue-400" />
                {uploading ? "Uploading resume..." : `${attached} saved as your resume`}
              </div>
            )}
            <textarea
              ref={textareaRef}
              rows={1}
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
              placeholder={
                recording
                  ? "Listening... speak in any language, press the square to stop"
                  : transcribing
                    ? "Finishing the last words..."
                    : "Ask Veyro to find jobs, in any language..."
              }
              className="block max-h-[200px] w-full resize-none bg-transparent px-2 py-2 text-sm text-white outline-none placeholder:text-gray-500"
            />
            <div className="flex items-center justify-between">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={uploading}
                title="Attach your resume (PDF)"
                className="flex h-9 w-9 items-center justify-center rounded-lg text-gray-400 hover:bg-white/5 hover:text-white disabled:opacity-40"
                aria-label="Attach resume"
              >
                <Paperclip size={18} />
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
                  className={`flex h-9 w-9 items-center justify-center rounded-lg transition disabled:opacity-40 ${
                    recording
                      ? "animate-pulse bg-red-500/20 text-red-300"
                      : "text-gray-400 hover:bg-white/5 hover:text-white"
                  }`}
                  aria-label={recording ? "Stop recording" : "Dictate"}
                >
                  {transcribing ? (
                    <Loader2 size={17} className="animate-spin" />
                  ) : recording ? (
                    <Square size={15} />
                  ) : (
                    <Mic size={18} />
                  )}
                </button>
                <button
                  type="button"
                  onClick={() => handleSend()}
                  disabled={!input.trim() || loading}
                  className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-600 text-white hover:bg-blue-500 disabled:opacity-30"
                  aria-label="Send"
                >
                  <ArrowUp size={18} />
                </button>
              </div>
            </div>
          </div>
          <p className="mt-1.5 text-center text-[11px] text-gray-600">
            Veyro prepares applications; you submit them on the job's own page.
          </p>
        </div>
      </div>
    </div>
  );
}
