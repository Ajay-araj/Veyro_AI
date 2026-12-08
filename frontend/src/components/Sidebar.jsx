import { useState } from "react";
import {
  Check,
  ClipboardList,
  Inbox,
  LifeBuoy,
  LogOut,
  MessageSquare,
  Pencil,
  Plus,
  Settings,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { signOut } from "../auth/supabase";

function groupLabel(dateText) {
  const date = new Date(dateText);
  const today = new Date();
  const days = Math.floor((today.setHours(0, 0, 0, 0) - new Date(date).setHours(0, 0, 0, 0)) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  return "Older";
}

/** Chat history on the left, with the account and settings at the bottom. */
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
      {open && <div onClick={onClose} className="fixed inset-0 z-30 bg-black/60 lg:hidden" />}
      <aside
        className={`${
          open ? "translate-x-0" : "-translate-x-full lg:hidden"
        } fixed inset-y-0 left-0 z-40 flex w-72 shrink-0 flex-col border-r border-white/10 bg-[#0b0f1a] transition-transform lg:static lg:translate-x-0`}
      >
        <div className="flex items-center justify-between px-4 pb-2 pt-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600">
              <Sparkles size={16} />
            </div>
            <span className="text-sm font-bold tracking-wide">VEYRO AI</span>
          </div>
          <button type="button" onClick={onClose} className="rounded-lg p-1.5 text-gray-400 hover:bg-white/10 lg:hidden" aria-label="Close menu">
            <X size={18} />
          </button>
        </div>

        <div className="space-y-1 px-3 py-2">
          <button
            type="button"
            onClick={onNewChat}
            className="flex w-full items-center gap-2.5 rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-500"
          >
            <Plus size={16} /> New chat
          </button>
          <button
            type="button"
            onClick={onOpenApplications}
            className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-gray-300 hover:bg-white/5"
          >
            <ClipboardList size={16} /> My applications
          </button>
          <button
            type="button"
            onClick={onOpenMessages}
            className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-gray-300 hover:bg-white/5"
          >
            <Inbox size={16} /> Messages
            {unreadMessages > 0 && (
              <span className="ml-auto rounded-full bg-blue-600 px-1.5 text-[11px] font-semibold text-white">
                {unreadMessages}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={onOpenDemoJobs}
            className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-gray-300 hover:bg-white/5"
          >
            <span className="flex w-4 justify-center">
              <span className="h-2 w-2 rounded-full bg-yellow-400" />
            </span>
            Demo jobs
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto px-3 pb-3">
          {conversations.length === 0 && (
            <p className="px-3 py-4 text-xs text-gray-500">Your chats will appear here.</p>
          )}
          {groups.map((group) => (
            <div key={group.label} className="mt-3">
              <p className="px-3 pb-1 text-[11px] font-medium text-gray-500">{group.label}</p>
              {group.items.map((conv) => (
                <div
                  key={conv.id}
                  className={`group flex items-center gap-1 rounded-lg pr-1 ${
                    conv.id === activeId ? "bg-white/10" : "hover:bg-white/5"
                  }`}
                >
                  {editingId === conv.id ? (
                    <>
                      <input
                        autoFocus
                        value={draftTitle}
                        onChange={(e) => setDraftTitle(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") commitRename(conv.id);
                          if (e.key === "Escape") setEditingId(null);
                        }}
                        className="min-w-0 flex-1 rounded bg-[#080b14] px-2 py-1.5 text-sm text-white outline-none"
                      />
                      <button type="button" onClick={() => commitRename(conv.id)} className="p-1 text-gray-300" aria-label="Save name">
                        <Check size={14} />
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => onSelect(conv.id)}
                        className="flex min-w-0 flex-1 items-center gap-2 px-3 py-2 text-left text-sm text-gray-200"
                        title={conv.title}
                      >
                        <MessageSquare size={14} className="shrink-0 text-gray-500" />
                        <span className="truncate">{conv.title}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setEditingId(conv.id);
                          setDraftTitle(conv.title);
                        }}
                        className="hidden p-1 text-gray-400 hover:text-white group-hover:block"
                        aria-label="Rename chat"
                      >
                        <Pencil size={13} />
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          if (window.confirm(`Delete "${conv.title}"? This can't be undone.`)) onDelete(conv.id);
                        }}
                        className="hidden p-1 text-gray-400 hover:text-red-300 group-hover:block"
                        aria-label="Delete chat"
                      >
                        <Trash2 size={13} />
                      </button>
                    </>
                  )}
                </div>
              ))}
            </div>
          ))}
        </nav>

        <button
          type="button"
          onClick={onOpenSupport}
          className="mx-3 mb-2 flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-gray-300 hover:bg-white/5"
        >
          <LifeBuoy size={16} /> Contact & support
        </button>
        <div className="flex items-center border-t border-white/10">
          <button
            type="button"
            onClick={onOpenSettings}
            className="flex min-w-0 flex-1 items-center gap-3 px-4 py-3 text-left hover:bg-white/5"
          >
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-blue-600/30 text-xs font-semibold text-blue-200">
              {initials || "Y"}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm text-white">{name}</p>
              <p className="truncate text-[11px] text-gray-500">
                {user?.email || profile?.target_role || "Set your target role"}
              </p>
            </div>
            <Settings size={16} className="shrink-0 text-gray-400" />
          </button>
          {user && (
            <button
              type="button"
              onClick={() => signOut()}
              className="mr-2 rounded-lg p-2 text-gray-400 hover:bg-white/10 hover:text-white"
              aria-label="Sign out"
              title="Sign out"
            >
              <LogOut size={16} />
            </button>
          )}
        </div>
      </aside>
    </>
  );
}
