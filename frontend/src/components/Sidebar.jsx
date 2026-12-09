import { useState } from "react";
import {
  Briefcase,
  Check,
  CircleHelp,
  Layers,
  LogOut,
  Mail,
  PanelLeft,
  Pencil,
  Plus,
  Settings,
  Trash2,
} from "lucide-react";
import { signOut } from "../auth/supabase";

const ICON = { size: 16, strokeWidth: 1.5 };

function groupLabel(dateText) {
  const date = new Date(dateText);
  const today = new Date();
  const days = Math.floor((today.setHours(0, 0, 0, 0) - new Date(date).setHours(0, 0, 0, 0)) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  return "Older";
}

function NavRow({ icon: Icon, label, onClick, children }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex w-full items-center justify-between rounded-control px-2 py-2 text-left text-ink transition-colors duration-150 hover:bg-surface-subtle"
    >
      <span className="flex items-center gap-2">
        <Icon {...ICON} className="text-ink-secondary" />
        <span className="text-small font-medium">{label}</span>
      </span>
      {children}
    </button>
  );
}

/** Navigation, chat history, and the account at the bottom. */
export default function Sidebar({
  open,
  onClose,
  conversations,
  activeId,
  onSelect,
  onNewChat,
  onRename,
  onDelete,
  onOpenApplications,
  onOpenDemoJobs,
  onOpenMessages,
  onOpenSupport,
  unreadMessages = 0,
  onOpenSettings,
  profile,
  user = null,
}) {
  const [editingId, setEditingId] = useState(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);

  const groups = [];
  for (const conv of conversations) {
    const label = groupLabel(conv.updated_at);
    const last = groups[groups.length - 1];
    if (last && last.label === label) last.items.push(conv);
    else groups.push({ label, items: [conv] });
  }

  const name = profile?.name || user?.user_metadata?.full_name || "You";
  const initials = name
    .split(" ")
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  function commitRename(id) {
    const title = draftTitle.trim();
    if (title) onRename(id, title);
    setEditingId(null);
  }

  return (
    <>
      {open && <div onClick={onClose} className="fixed inset-0 z-30 bg-ink/20 lg:hidden" />}
      <aside
        className={`${
          open ? "translate-x-0" : "-translate-x-full lg:hidden"
        } fixed inset-y-0 left-0 z-40 flex w-[264px] shrink-0 flex-col border-r border-hairline bg-paper transition-transform duration-200 lg:static lg:translate-x-0`}
      >
        <div className="flex flex-col gap-4 p-4 pb-3">
          <div className="flex items-center justify-between px-1">
            <span className="font-display text-[22px] leading-none text-ink">Veyro</span>
            <button
              type="button"
              onClick={onClose}
              className="inline-flex h-7 w-7 items-center justify-center rounded-control text-ink-secondary transition-colors duration-150 hover:bg-surface-subtle hover:text-ink"
              aria-label="Hide sidebar"
              title="Hide sidebar"
            >
              <PanelLeft {...ICON} />
            </button>
          </div>

          <button
            type="button"
            onClick={onNewChat}
            className="inline-flex w-full items-center justify-center gap-2 rounded-control border border-primary bg-surface px-4 py-2 text-small font-medium text-primary transition-colors duration-150 hover:bg-primary-tint"
          >
            <Plus {...ICON} /> New chat
          </button>

          <nav aria-label="Workspace" className="flex flex-col gap-0.5">
            <NavRow icon={Briefcase} label="Applications" onClick={onOpenApplications} />
            <NavRow icon={Mail} label="Messages" onClick={onOpenMessages}>
              {unreadMessages > 0 && (
                <span className="rounded-control border border-hairline bg-primary-tint px-1.5 font-mono text-label text-primary">
                  {unreadMessages}
                </span>
              )}
            </NavRow>
            <NavRow icon={Layers} label="Demo jobs" onClick={onOpenDemoJobs}>
              <span className="h-2 w-2 rounded-full bg-waiting" title="Demo data" />
            </NavRow>
          </nav>
        </div>

        <nav aria-label="Recent chats" className="flex-1 overflow-y-auto border-t border-hairline px-4 pb-3 pt-3">
          <p className="px-2 text-label font-medium text-ink-secondary">Recent</p>
          {conversations.length === 0 && (
            <p className="px-2 py-3 text-small text-ink-secondary">Your chats will appear here.</p>
          )}
          {groups.map((group) => (
            <div key={group.label} className="mt-3 flex flex-col gap-0.5">
              <p className="px-2 pb-1 font-mono text-label text-ink-secondary">{group.label}</p>
              {group.items.map((conv) => {
                const active = conv.id === activeId;
                if (editingId === conv.id) {
                  return (
                    <div key={conv.id} className="flex items-center gap-1">
                      <input
                        autoFocus
                        value={draftTitle}
                        onChange={(e) => setDraftTitle(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") commitRename(conv.id);
                          if (e.key === "Escape") setEditingId(null);
                        }}
                        className="min-w-0 flex-1 rounded-control border border-primary bg-surface px-2 py-1.5 text-small outline-none"
                      />
                      <button
                        type="button"
                        onClick={() => commitRename(conv.id)}
                        className="rounded-control p-1.5 text-primary hover:bg-surface-subtle"
                        aria-label="Save name"
                      >
                        <Check {...ICON} />
                      </button>
                    </div>
                  );
                }
                if (confirmDeleteId === conv.id) {
                  return (
                    <div
                      key={conv.id}
                      className="flex items-center justify-between gap-2 rounded-control border border-hairline bg-surface px-2 py-1.5 text-small"
                    >
                      <span className="truncate text-ink-secondary">Delete this chat?</span>
                      <span className="flex shrink-0 gap-1">
                        <button
                          type="button"
                          onClick={() => {
                            setConfirmDeleteId(null);
                            onDelete(conv.id);
                          }}
                          className="rounded-control bg-rejected px-2 py-0.5 text-label font-medium text-white"
                        >
                          Delete
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="rounded-control px-2 py-0.5 text-label text-ink-secondary hover:text-ink"
                        >
                          Cancel
                        </button>
                      </span>
                    </div>
                  );
                }
                return (
                  <div
                    key={conv.id}
                    className={`group flex items-center gap-1 rounded-control px-2 py-1.5 transition-colors duration-150 ${
                      active ? "border border-hairline bg-surface" : "border border-transparent hover:bg-surface-subtle"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => onSelect(conv.id)}
                      className={`min-w-0 flex-1 truncate text-left text-small ${active ? "font-medium" : ""}`}
                      title={conv.title}
                    >
                      {conv.title}
                    </button>
                    <span className="hidden shrink-0 items-center group-hover:flex group-focus-within:flex">
                      <button
                        type="button"
                        onClick={() => {
                          setEditingId(conv.id);
                          setDraftTitle(conv.title);
                        }}
                        className="rounded p-1 text-ink-secondary hover:text-ink"
                        aria-label="Rename chat"
                      >
                        <Pencil size={14} strokeWidth={1.5} />
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(conv.id)}
                        className="rounded p-1 text-ink-secondary hover:text-rejected"
                        aria-label="Delete chat"
                      >
                        <Trash2 size={14} strokeWidth={1.5} />
                      </button>
                    </span>
                  </div>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="flex flex-col gap-2 border-t border-hairline p-4 pt-3">
          <button
            type="button"
            onClick={onOpenSupport}
            className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-small text-ink-secondary transition-colors duration-150 hover:bg-surface-subtle hover:text-ink"
          >
            <CircleHelp {...ICON} /> Contact & support
          </button>
          <div className="flex items-center justify-between gap-2 rounded-control border border-hairline bg-surface px-2 py-2">
            <button type="button" onClick={onOpenSettings} className="flex min-w-0 flex-1 items-center gap-2 text-left">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-control bg-primary-tint font-mono text-label text-primary">
                {initials || "Y"}
              </span>
              <span className="flex min-w-0 flex-col">
                <span className="truncate text-small font-medium">{name}</span>
                <span className="truncate font-mono text-label text-ink-secondary">
                  {user?.email || profile?.target_role || "Set your target role"}
                </span>
              </span>
            </button>
            <span className="flex shrink-0 items-center">
              <button
                type="button"
                onClick={onOpenSettings}
                className="rounded p-1 text-ink-secondary hover:bg-surface-subtle hover:text-ink"
                aria-label="Settings"
                title="Settings"
              >
                <Settings {...ICON} />
              </button>
              {user && (
                <button
                  type="button"
                  onClick={() => signOut()}
                  className="rounded p-1 text-ink-secondary hover:bg-surface-subtle hover:text-ink"
                  aria-label="Sign out"
                  title="Sign out"
                >
                  <LogOut {...ICON} />
                </button>
              )}
            </span>
          </div>
        </div>
      </aside>
    </>
  );
}
