import { PanelLeftClose, PanelLeftOpen } from "lucide-react";

/** The show/hide sidebar button: a small dark button with a soft blue glow on hover. */
export default function SidebarToggle({ open, onClick }) {
  const Icon = open ? PanelLeftClose : PanelLeftOpen;
  const label = open ? "Hide sidebar" : "Show sidebar";
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className="inline-flex h-8 w-8 items-center justify-center rounded-[10px] border border-[#24252b] bg-[#121316] text-[#9b9ea8] shadow-[inset_0_1px_0_rgba(255,255,255,0.05)] transition-all duration-150 hover:border-[#2f4a78] hover:text-white hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.06),0_0_14px_rgba(59,130,246,0.35)]"
    >
      <Icon size={16} strokeWidth={1.75} />
    </button>
  );
}
