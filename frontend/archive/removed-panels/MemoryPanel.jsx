import { useState } from "react";
import { Trash2 } from "lucide-react";
import { createMemory, deleteMemoryItem, extractApiError } from "../api/veyroApi";
import { LoadingCard, StatusBanner } from "./StatusBanner";

export default function MemoryPanel({
  memories,
  memoryLoading,
  onMemoriesChanged,
  onBackToChat,
}) {
  const [category, setCategory] = useState("skill");
  const [memoryText, setMemoryText] = useState("");
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState(null);
  const [statusMsg, setStatusMsg] = useState({ type: "", text: "" });

  async function handleAddMemory() {
    if (!category.trim() || !memoryText.trim() || saving) {
      setStatusMsg({
        type: "error",
        text: "Please enter both a category and memory text.",
      });
      return;
    }

    setSaving(true);
    setStatusMsg({ type: "", text: "" });
    try {
      await createMemory(category.trim(), memoryText.trim());
      setMemoryText("");
      await onMemoriesChanged();
      setStatusMsg({
        type: "success",
        text: "Memory saved and synced to the RAG vector store.",
      });
    } catch (error) {
      setStatusMsg({
        type: "error",
        text: extractApiError(error, "Unable to save memory."),
      });
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteMemory(memoryId) {
    if (!window.confirm("Delete this saved memory?")) return;
    setDeletingId(memoryId);
    setStatusMsg({ type: "", text: "" });
    try {
      await deleteMemoryItem(memoryId);
      await onMemoriesChanged();
      setStatusMsg({
        type: "success",
        text: "Memory deleted successfully.",
      });
    } catch (error) {
      setStatusMsg({
        type: "error",
        text: extractApiError(error, "Unable to delete memory."),
      });
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <section className="flex-1 overflow-y-auto px-4 py-8">
      <div className="mx-auto max-w-3xl">
        <h2 className="mb-2 text-2xl font-bold">Career Memory</h2>
        <p className="mb-6 text-sm text-gray-400">
          Manage the skills, preferences, and career goals VEYRO AI remembers about you.
        </p>

        <StatusBanner
          type={statusMsg.type || "info"}
          message={statusMsg.text}
          onDismiss={() => setStatusMsg({ type: "", text: "" })}
        />

        <div className="mb-8 rounded-2xl border border-white/10 bg-[#111827] p-5">
          <h3 className="mb-4 font-semibold">Add a new memory</h3>

          <div className="mb-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
            >
              <option value="skill">skill</option>
              <option value="career_goal">career_goal</option>
              <option value="education">education</option>
              <option value="experience">experience</option>
              <option value="location">location</option>
              <option value="preference">preference</option>
            </select>

            <input
              value={memoryText}
              onChange={(e) => setMemoryText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleAddMemory();
              }}
              placeholder="Information to remember (e.g. Prefers remote Python roles)"
              className="sm:col-span-2 rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
            />
          </div>

          <button
            type="button"
            onClick={handleAddMemory}
            disabled={saving}
            className="rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
          >
            {saving ? "Saving..." : "Add Memory"}
          </button>
        </div>

        <h3 className="mb-4 font-semibold">
          Saved Information ({memories.length})
        </h3>

        {memoryLoading ? (
          <LoadingCard label="Loading saved memories..." />
        ) : memories.length === 0 ? (
          <div className="rounded-2xl border border-white/10 bg-[#111827] p-6 text-center text-sm text-gray-500">
            No memories saved yet.
          </div>
        ) : (
          <div className="space-y-3">
            {memories.map((item) => (
              <div
                key={item.id}
                className="flex items-center justify-between gap-4 rounded-xl border border-white/10 bg-[#111827] p-4"
              >
                <div>
                  <span className="inline-block rounded-full bg-blue-500/10 px-2.5 py-0.5 text-xs font-medium text-blue-400">
                    {item.category}
                  </span>
                  <p className="mt-1.5 text-sm text-gray-200">{item.memory}</p>
                </div>

                <button
                  type="button"
                  onClick={() => handleDeleteMemory(item.id)}
                  disabled={deletingId === item.id}
                  className="rounded-lg p-2 text-gray-400 hover:bg-red-500/10 hover:text-red-400 disabled:opacity-40"
                  title="Delete memory"
                >
                  <Trash2 size={18} />
                </button>
              </div>
            ))}
          </div>
        )}

        <button
          type="button"
          onClick={onBackToChat}
          className="mt-8 rounded-xl border border-white/10 px-5 py-3 text-sm text-gray-300 hover:bg-white/5"
        >
          Back to Career Agent
        </button>
      </div>
    </section>
  );
}
