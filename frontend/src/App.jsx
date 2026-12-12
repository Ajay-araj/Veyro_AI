import { useCallback, useEffect, useState } from "react";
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
import SidebarToggle from "./components/SidebarToggle";
import VeyroLogo from "./components/VeyroLogo";

/**
 * Veyro is one chat with a history sidebar. Job search, scoring and the apply
 * kit all happen in the chat; Settings holds the profile, resumes and keys.
 */
export default function App({ user = null }) {
  // The sidebar starts closed; the menu button at the top left opens it.
  const [sidebarOpen, setSidebarOpen] = useState(false);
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

      <main className="relative flex min-w-0 flex-1 flex-col">
        {/* No top bar: with the sidebar closed, just its button and the name float at the top left. */}
        {!sidebarOpen && (
          <div className="absolute left-3 top-3 z-20 flex items-center gap-2.5">
            <SidebarToggle open={false} onClick={() => setSidebarOpen(true)} />
            <button
              type="button"
              onClick={newChat}
              title="Home"
              aria-label="Veyro AI home"
              className="flex items-center gap-2 rounded-[8px] transition-opacity duration-150 hover:opacity-85"
            >
              <VeyroLogo size={20} />
              <span className="text-[16px] font-semibold tracking-[-0.02em] text-white">Veyro AI</span>
            </button>
          </div>
        )}

        {(aiWarning || loadError) && (
          <div
            className={`relative z-10 mx-4 rounded-[10px] border border-[#4a3a17] bg-waiting-surface px-4 py-2 text-small text-on-waiting ${
              sidebarOpen ? "mt-3" : "mt-14"
            }`}
          >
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
