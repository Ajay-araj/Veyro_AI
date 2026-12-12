import { useState } from "react";
import {
  Check,
  CircleHelp,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { signOut } from "../auth/supabase";
import ShapeGlyph from "./ShapeGlyph";
import VeyroLogo from "./VeyroLogo";
import SidebarToggle from "./SidebarToggle";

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

function NavRow({ shape, label, onClick, children }) {
  const [hover, setHover] = useState(false);
  return (
    <button
      type="button"
      onClick={onClick}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      onFocus={() => setHover(true)}
      onBlur={() => setHover(false)}
      className="group flex w-full items-center justify-between rounded-[10px] px-2 py-2 text-left transition-colors duration-150 hover:bg-[#16171b]"
    >
      <span className="flex items-center gap-3">
        <ShapeGlyph shape={shape} size={22} active={hover} />
        <span className="text-[14px] text-[#c9cbd2] group-hover:text-white">{label}</span>
      </span>
      {children}
    </button>
  );
}

// A dark card with a double edge and a faint light-blue glow (New chat, profile).
const GLOW_CARD =
  "rounded-[14px] border border-[#2a2c34] bg-[#101114] bg-[radial-gradient(120%_160%_at_0%_0%,rgba(59,130,246,0.16),transparent_55%)] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.04),0_0_0_3px_#0a0a0c,0_0_0_4px_#1d1f25,0_0_22px_rgba(59,130,246,0.10)] hover:border-[#343846]";

/** A small icon button whose dotted icon animates while hovered. */
function GlyphButton({ shape, label, onClick, danger = false }) {
  const [hover, setHover] = useState(false);
  return (
    <button
      type="button"
      onClick={onClick}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      onFocus={() => setHover(true)}
      onBlur={() => setHover(false)}
      aria-label={label}
      title={label}
      className={`rounded-[8px] p-1.5 transition-colors duration-150 ${danger ? "hover:bg-[#2c1416]" : "hover:bg-white/5"}`}
    >
      <ShapeGlyph shape={shape} size={18} idle active={hover} />
    </button>
  );
}

/** Google profile picture, or initials if there isn't one (or it fails to load). */
function Avatar({ url, initials }) {
  const [failed, setFailed] = useState(false);
  if (url && !failed) {
    return (
      <img
        src={url}
        alt=""
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
        className="h-10 w-10 shrink-0 rounded-full object-cover ring-1 ring-white/10"
      />
    );
  }
  return (
    <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#132544] text-[13px] font-semibold text-[#a9c7ff] ring-1 ring-white/10">
      {initials}
    </span>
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
  const [hoverId, setHoverId] = useState(null);

  const groups = [];
  for (const conv of conversations) {
    const label = groupLabel(conv.updated_at);
    const last = groups[groups.length - 1];
    if (last && last.label === label) last.items.push(conv);
    else groups.push({ label, items: [conv] });
  }

  const name = profile?.name || user?.user_metadata?.full_name || user?.user_metadata?.name || "You";
  const avatarUrl = user?.user_metadata?.avatar_url || user?.user_metadata?.picture || null;
  const handle = user?.email ? `@${user.email.split("@")[0]}` : profile?.target_role || "Set your target role";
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
        } fixed inset-y-0 left-0 z-40 flex w-[264px] shrink-0 flex-col border-r border-[#1c1d22] bg-[#0a0a0c] transition-transform duration-200 lg:static lg:translate-x-0`}
      >
        <div className="flex flex-col gap-4 p-4 pb-3">
          <div className="flex items-center justify-between px-1">
            <button
              type="button"
              onClick={onNewChat}
              title="Home"
              aria-label="Veyro AI home"
              className="flex items-center gap-2 rounded-[8px] transition-opacity duration-150 hover:opacity-85"
            >
              <VeyroLogo size={22} />
              <span className="text-[17px] font-semibold leading-none tracking-[-0.02em] text-white">Veyro AI</span>
            </button>
            <SidebarToggle open onClick={onClose} />
          </div>

          <button
            type="button"
            onClick={onNewChat}
            className={`${GLOW_CARD} inline-flex w-full items-center gap-2 px-3 py-2.5 text-[14px] font-semibold text-[#e4e6eb] transition-colors duration-150 hover:text-white`}
          >
            <Plus size={16} strokeWidth={1.75} className="text-[#9b9ea8]" /> New chat
          </button>

          <nav aria-label="Workspace" className="flex flex-col gap-0.5">
            <p className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-[0.08em] text-[#6f727c]">Workspace</p>
            <NavRow shape="briefcase" label="Applications" onClick={onOpenApplications} />
            <NavRow shape="chat" label="Messages" onClick={onOpenMessages}>
              {unreadMessages > 0 && (
                <span className="min-w-[20px] rounded-full bg-[#1f2a40] px-1.5 text-center font-mono text-[11px] leading-5 text-[#a9c7ff]">
                  {unreadMessages}
                </span>
              )}
            </NavRow>
            <NavRow shape="layers" label="Demo jobs" onClick={onOpenDemoJobs}>
              <span className="rounded-full border border-waiting/30 bg-waiting-surface px-2 text-[10px] font-semibold uppercase leading-5 tracking-wide text-on-waiting">
                Demo
              </span>
            </NavRow>
          </nav>
        </div>

        <nav aria-label="Recent chats" className="flex-1 overflow-y-auto border-t border-hairline px-4 pb-3 pt-3">
          <p className="px-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-[#6f727c]">Recent chats</p>
          {conversations.length === 0 && (
            <p className="px-2 py-3 text-small text-ink-secondary">Your chats will appear here.</p>
          )}
          {groups.map((group) => (
            <div key={group.label} className="mt-3 flex flex-col gap-0.5">
              <p className="px-2 pb-1 text-[11px] font-medium text-[#5d606a]">{group.label}</p>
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
                    onMouseEnter={() => setHoverId(conv.id)}
                    onMouseLeave={() => setHoverId((id) => (id === conv.id ? null : id))}
                    className={`group relative flex items-center gap-1 rounded-[10px] px-2 py-1.5 transition-colors duration-150 ${
                      active
                        ? "bg-gradient-to-r from-[#16233d] to-[#121316] text-white"
                        : "text-[#b8bbc4] hover:bg-[#17181d] hover:text-white"
                    }`}
                  >
                    {active && (
                      <span className="absolute inset-y-1.5 left-0 w-[3px] rounded-full bg-[#3b82f6] shadow-[0_0_8px_rgba(59,130,246,0.8)]" />
                    )}
                    <span className="ml-0.5 shrink-0">
                      <ShapeGlyph shape="chat" size={17} idle active={active || hoverId === conv.id} />
                    </span>
                    <button
                      type="button"
                      onClick={() => onSelect(conv.id)}
                      className={`min-w-0 flex-1 truncate pl-1 text-left text-[13.5px] ${active ? "font-medium" : ""}`}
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
          <div className={`${GLOW_CARD} flex items-center gap-3 p-2.5`}>
            <button
              type="button"
              onClick={onOpenSettings}
              className="flex min-w-0 flex-1 items-center gap-3 text-left"
              title="Settings"
            >
              <Avatar url={avatarUrl} initials={initials || "Y"} />
              <span className="flex min-w-0 flex-col">
                <span className="truncate text-[14px] font-semibold text-white">{name}</span>
                <span className="truncate text-[12.5px] text-[#8e919b]">{handle}</span>
              </span>
            </button>
            <span className="flex shrink-0 items-center gap-0.5">
              <GlyphButton shape="gear" label="Settings" onClick={onOpenSettings} />
              {user && (
                <GlyphButton shape="logout" label="Log out" onClick={() => signOut()} danger />
              )}
            </span>
          </div>
        </div>
      </aside>
    </>
  );
}
