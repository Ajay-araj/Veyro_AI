import { useCallback, useEffect, useState } from "react";
import { Menu } from "lucide-react";
import {
  deleteConversation,
  getConversation,
  getHealth,
  getProfile,
  getUnreadCount,
  listConversations,
  listResumes,
  renameConversation,
  saveProfile,
} from "./api/veyroApi";
import AgentChatPanel from "./components/AgentChatPanel";
import { toAssistantMessage } from "./chatMessages";
import ApplicationsDrawer from "./components/ApplicationsDrawer";
import DemoJobsDrawer from "./components/DemoJobsDrawer";
import MessagesDrawer from "./components/MessagesDrawer";
import SupportModal from "./components/SupportModal";
import SettingsModal from "./components/SettingsModal";
import Sidebar from "./components/Sidebar";

/**
 * Veyro is one chat with a history sidebar. Job search, scoring and the apply
 * kit all happen in the chat; Settings holds the profile, resumes and keys.
 */
export default function App({ user = null }) {
  const [sidebarOpen, setSidebarOpen] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth >= 1024 : true
  );
  const [conversations, setConversations] = useState([]);
  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [profile, setProfile] = useState(null);
  const [resumes, setResumes] = useState([]);
  const [applicationsOpen, setApplicationsOpen] = useState(false);
  const [demoOpen, setDemoOpen] = useState(false);
  const [messagesOpen, setMessagesOpen] = useState(false);
  const [supportOpen, setSupportOpen] = useState(false);
  const [unread, setUnread] = useState(0);

  const refreshUnread = useCallback(() => {
    getUnreadCount()
      .then(setUnread)
      .catch(() => {});
  }, []);
  // New company replies show as a count on Messages, checked every 15 s.
  useEffect(() => {
    refreshUnread();
    const timer = setInterval(refreshUnread, 15000);
    return () => clearInterval(timer);
  }, [refreshUnread]);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [aiWarning, setAiWarning] = useState("");
  const [loadError, setLoadError] = useState("");

  const refreshConversations = useCallback(async () => {
    try {
      setConversations((await listConversations()) || []);
    } catch {
      // The chat shows connection errors itself.
    }
  }, []);

  const refreshResumes = useCallback(async () => {
    try {
      setResumes((await listResumes()) || []);
    } catch {
      // Same as above.
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([listConversations(), listResumes(), getProfile()])
      .then(([convs, res, prof]) => {
        if (!active) return;
        setConversations(convs || []);
        setResumes(res || []);
        setProfile(prof);
      })
      .catch(() => active && setLoadError("Can't reach the Veyro backend. Start it, then reload this page."));
    getHealth()
      .then((health) => {
        if (!active || !health?.providers) return;
        const primary = health.providers[health.primary_provider];
        if (primary && !primary.configured) {
          setAiWarning(
            `${health.primary_provider} isn't configured on the running backend, so answers use the fallback. Restart the backend after adding its key.`
          );
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  function closeSidebarOnMobile() {
    if (typeof window !== "undefined" && window.innerWidth < 1024) setSidebarOpen(false);
  }

  function newChat() {
    setConversationId(null);
    setMessages([]);
    closeSidebarOnMobile();
  }

  async function openConversation(id) {
    closeSidebarOnMobile();
    if (id === conversationId) return;
    try {
      const detail = await getConversation(id);
      setConversationId(id);
      setMessages(
        detail.messages.map((m) =>
          m.role === "user"
            ? { role: "user", content: m.content, attachment: m.payload?.attachment || null }
            : toAssistantMessage({ ...m.payload, content: m.content, content_english: m.content_english })
        )
      );
    } catch {
      setLoadError("Couldn't open that chat.");
      refreshConversations();
    }
  }

  async function handleRename(id, title) {
    await renameConversation(id, title).catch(() => {});
    refreshConversations();
  }

  async function handleDelete(id) {
    await deleteConversation(id).catch(() => {});
    if (id === conversationId) newChat();
    refreshConversations();
  }

  async function handleResumeUploaded(resumeId) {
    await refreshResumes();
    // The newest upload becomes the resume Veyro uses.
    try {
      setProfile(await saveProfile({ ...(profile || {}), default_resume_id: resumeId }));
    } catch {
      // Not fatal: the newest resume is used anyway.
    }
  }

  return (
    <div className="flex h-screen overflow-hidden bg-paper text-ink">
      <Sidebar
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        conversations={conversations}
        activeId={conversationId}
        onSelect={openConversation}
        onNewChat={newChat}
        onRename={handleRename}
        onDelete={handleDelete}
        onOpenApplications={() => {
          setApplicationsOpen(true);
          closeSidebarOnMobile();
        }}
        onOpenDemoJobs={() => {
          setDemoOpen(true);
          closeSidebarOnMobile();
        }}
        onOpenMessages={() => {
          setMessagesOpen(true);
          closeSidebarOnMobile();
        }}
        onOpenSupport={() => {
          setSupportOpen(true);
          closeSidebarOnMobile();
        }}
        unreadMessages={unread}
        onOpenSettings={() => {
          setSettingsOpen(true);
          closeSidebarOnMobile();
        }}
        profile={profile}
        user={user}
      />

      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-11 shrink-0 items-center gap-2 border-b border-hairline px-4">
          {!sidebarOpen && (
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              className="inline-flex h-7 w-7 items-center justify-center rounded-control text-ink-secondary hover:bg-surface-subtle hover:text-ink"
              aria-label="Show sidebar"
              title="Show sidebar"
            >
              <Menu size={16} strokeWidth={1.5} />
            </button>
          )}
          <span className="truncate text-small font-medium">
            {conversations.find((c) => c.id === conversationId)?.title || "New chat"}
          </span>
        </header>

        {(aiWarning || loadError) && (
          <div className="border-b border-hairline bg-waiting-surface px-4 py-2 text-small text-on-waiting">
            {loadError || aiWarning}
          </div>
        )}

        <AgentChatPanel
          conversationId={conversationId}
          onConversationStarted={(id) => {
            setConversationId(id);
            refreshConversations();
          }}
          messages={messages}
          setMessages={setMessages}
          profile={profile}
          resumes={resumes}
          onResumeUploaded={handleResumeUploaded}
          onOpenSettings={() => setSettingsOpen(true)}
        />
      </main>

      {applicationsOpen && <ApplicationsDrawer onClose={() => setApplicationsOpen(false)} />}
      {messagesOpen && (
        <MessagesDrawer
          onClose={() => {
            setMessagesOpen(false);
            refreshUnread();
          }}
          onChanged={refreshUnread}
        />
      )}
      {supportOpen && <SupportModal onClose={() => setSupportOpen(false)} onSent={refreshUnread} />}
      {demoOpen && (
        <DemoJobsDrawer
          resumeId={profile?.default_resume_id || resumes[0]?.id || null}
          onClose={() => setDemoOpen(false)}
          onOpenApplications={() => {
            setDemoOpen(false);
            setApplicationsOpen(true);
          }}
        />
      )}
      {settingsOpen && (
        <SettingsModal
          profile={profile}
          resumes={resumes}
          onClose={() => setSettingsOpen(false)}
          onProfileSaved={setProfile}
          onResumesChanged={refreshResumes}
        />
      )}
    </div>
  );
}
