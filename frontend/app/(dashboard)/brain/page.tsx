"use client";

import { useState, useEffect, useCallback } from "react";
import {
  BrainCircuit,
  Trash2,
  Plus,
  Sparkles,
  CheckCircle2,
  Pencil,
  Check,
  X,
  Search,
  ArrowLeft,
} from "lucide-react";
import { useAuth } from "@/components/auth/AuthProvider";
import clsx from "clsx";
import Link from "next/link";

import { memoryClient } from "@/lib/api/memory";
import {
  Memory,
  MemoryTypeValue,
  MEMORY_TYPE_OPTIONS,
  MEMORY_TYPE_LABELS,
} from "@/types/memory";
import { useToast } from "@/components/ui/ToastContext";

const FILTER_OPTIONS: { value: string | null; label: string }[] = [
  { value: null, label: "All" },
  ...MEMORY_TYPE_OPTIONS.map((o) => ({ value: o.value, label: o.label })),
];

function getTypeBadgeClass(memoryType: string): string {
  switch (memoryType) {
    case "preference":
    case "communication_preference":
      return "bg-accent/10 text-accent border border-accent/20";
    case "ongoing_project":
    case "goal":
      return "bg-success/10 text-success border border-success/20";
    case "identity_name":
    case "identity_other":
    case "identity":
      return "bg-blue-500/10 text-blue-400 border border-blue-500/20";
    case "temporary_information":
      return "bg-amber-500/10 text-amber-400 border border-amber-500/20";
    default:
      return "bg-primary/10 text-primary border border-primary/20";
  }
}

function getTypeGlowClass(memoryType: string): string {
  switch (memoryType) {
    case "preference":
    case "communication_preference":
      return "bg-accent";
    case "ongoing_project":
    case "goal":
      return "bg-success";
    case "identity_name":
    case "identity_other":
    case "identity":
      return "bg-blue-500";
    case "temporary_information":
      return "bg-amber-500";
    default:
      return "bg-primary";
  }
}

function formatSource(source?: string): string {
  if (!source) return "auto";
  if (source === "user_explicit") return "learned";
  return source;
}

export default function BrainPage() {
  const { isAuthenticated, isAuthLoaded } = useAuth();
  const { showErrorToast, showToast } = useToast();
  const [memories, setMemories] = useState<Memory[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [filter, setFilter] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [activeSearch, setActiveSearch] = useState<string | null>(null);

  const [newMemory, setNewMemory] = useState("");
  const [newType, setNewType] = useState<MemoryTypeValue>("useful_context");
  const [isAdding, setIsAdding] = useState(false);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editContent, setEditContent] = useState("");
  const [editType, setEditType] = useState<MemoryTypeValue>("useful_context");
  const [isSavingEdit, setIsSavingEdit] = useState(false);

  const fetchMemories = useCallback(async () => {
    if (!isAuthLoaded) return;
    if (!isAuthenticated) {
      setMemories([]);
      setIsLoading(false);
      return;
    }
    setIsLoading(true);
    try {
      const data = activeSearch
        ? await memoryClient.search(activeSearch, 20)
        : await memoryClient.list(filter || undefined);
      setMemories(data);
    } catch (e) {
      console.error(e);
      showErrorToast(e);
    } finally {
      setIsLoading(false);
    }
  }, [isAuthLoaded, isAuthenticated, filter, activeSearch, showErrorToast]);

  useEffect(() => {
    if (!isAuthLoaded) return;
    let active = true;
    if (!isAuthenticated) {
      Promise.resolve().then(() => {
        if (!active) return;
        setMemories([]);
        setIsLoading(false);
      });
      return () => {
        active = false;
      };
    }
    const req = activeSearch
      ? memoryClient.search(activeSearch, 20)
      : memoryClient.list(filter || undefined);
    req
      .then((data) => {
        if (active) setMemories(data);
      })
      .catch((e) => {
        if (active) {
          console.error(e);
          showErrorToast(e);
        }
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [isAuthLoaded, isAuthenticated, filter, activeSearch, showErrorToast]);

  const handleDelete = async (id: string) => {
    if (!confirm("Forget this memory forever?")) return;
    try {
      await memoryClient.delete(id);
      setMemories((prev) => prev.filter((m) => m.id !== id));
      showToast("Memory forgotten.", "success");
    } catch (e) {
      console.error(e);
      showErrorToast(e);
    }
  };

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    const content = newMemory.trim();
    if (!content) return;
    setIsAdding(true);
    try {
      await memoryClient.create({
        content,
        memory_type: newType,
        importance: newType === "temporary_information" ? 0.5 : 0.8,
        source: "manual",
      });
      setNewMemory("");
      setActiveSearch(null);
      setSearchQuery("");
      showToast("Memory saved successfully.", "success");
      fetchMemories();
    } catch (e) {
      console.error(e);
      showErrorToast(e);
    } finally {
      setIsAdding(false);
    }
  };

  const startEdit = (mem: Memory) => {
    setEditingId(mem.id);
    setEditContent(mem.content);
    const known = MEMORY_TYPE_OPTIONS.some((o) => o.value === mem.memory_type);
    setEditType((known ? mem.memory_type : "useful_context") as MemoryTypeValue);
  };

  const cancelEdit = () => {
    setEditingId(null);
    setEditContent("");
  };

  const saveEdit = async (id: string) => {
    const trimmed = editContent.trim();
    if (!trimmed) return;
    setIsSavingEdit(true);
    try {
      const updated = await memoryClient.update(id, {
        content: trimmed,
        memory_type: editType,
      });
      setMemories((prev) => prev.map((m) => (m.id === id ? updated : m)));
      setEditingId(null);
      showToast("Memory updated.", "success");
    } catch (e) {
      console.error(e);
      showErrorToast(e);
    } finally {
      setIsSavingEdit(false);
    }
  };

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = searchQuery.trim();
    setIsLoading(true);
    setActiveSearch(trimmed || null);
  };

  const clearSearch = () => {
    setSearchQuery("");
    setIsLoading(true);
    setActiveSearch(null);
  };

  return (
    <div className="flex-1 flex flex-col h-full bg-[#0A0D14] text-white">
      {/* Header */}
      <header className="h-16 border-b border-white/5 flex items-center justify-between px-6 bg-background/80 backdrop-blur-md sticky top-0 z-10">
        <div className="flex items-center gap-4">
          <Link href="/chat" className="p-2 hover:bg-white/5 rounded-md text-text-muted hover:text-white transition-colors">
            <ArrowLeft className="w-5 h-5" />
          </Link>
          <div className="flex items-center gap-3">
            <div className="p-1.5 bg-primary/20 rounded-lg border border-primary/30 text-primary">
              <BrainCircuit className="w-5 h-5" />
            </div>
            <h2 className="font-semibold text-text-primary text-lg tracking-wide">LYSTRA Brain</h2>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <div className="flex-1 overflow-y-auto p-6 md:p-10 custom-scrollbar">
        <div className="max-w-5xl mx-auto">

          <div className="mb-10 text-center">
            <h1 className="text-4xl font-bold bg-clip-text text-transparent bg-gradient-to-r from-primary via-accent to-primary animate-gradient-x pb-2">
              Memory Matrix
            </h1>
            <p className="text-text-muted mt-2 max-w-xl mx-auto text-sm">
              LYSTRA autonomously learns your preferences, goals, and facts through conversation. Everything stored here is encrypted and indexed in vector space.
            </p>
          </div>

          {/* Add Memory Form */}
          <div className="bg-[#121620] border border-white/5 p-4 rounded-2xl shadow-xl mb-5 relative group">
            <div className="absolute -inset-0.5 bg-gradient-to-r from-primary/10 to-accent/10 rounded-2xl blur opacity-20 group-focus-within:opacity-60 transition duration-500"></div>
            <form onSubmit={handleAdd} className="relative flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
              <div className="flex items-center gap-3 flex-1 min-w-0">
                <div className="p-3 bg-white/5 rounded-xl text-text-muted shrink-0">
                  <Plus className="w-5 h-5" />
                </div>
                <input
                  type="text"
                  value={newMemory}
                  onChange={(e) => setNewMemory(e.target.value)}
                  placeholder="Teach LYSTRA a new fact about yourself..."
                  className="flex-1 min-w-0 bg-transparent border-none focus:outline-none text-white placeholder:text-white/20 text-sm"
                  disabled={isAdding}
                />
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <select
                  aria-label="Memory category"
                  value={newType}
                  onChange={(e) => setNewType(e.target.value as MemoryTypeValue)}
                  disabled={isAdding}
                  className="bg-white/5 border border-white/10 rounded-xl px-3 py-2.5 text-xs text-gray-200 focus:outline-none focus:border-primary/50"
                >
                  {MEMORY_TYPE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value} className="bg-[#121620] text-white">
                      {opt.label}
                    </option>
                  ))}
                </select>
                <button
                  type="submit"
                  disabled={!newMemory.trim() || isAdding}
                  className={clsx(
                    "px-5 py-2.5 rounded-xl text-sm font-medium transition-all duration-300 flex items-center gap-2",
                    newMemory.trim() && !isAdding
                      ? "bg-primary text-white hover:bg-primary-light shadow-[0_4px_12px_rgba(124,58,237,0.3)]"
                      : "bg-white/5 text-text-muted cursor-not-allowed"
                  )}
                >
                  {isAdding ? "Saving..." : "Memorize"}
                </button>
              </div>
            </form>
          </div>

          {/* Semantic Search */}
          <form onSubmit={handleSearch} className="flex items-center gap-2 mb-6 max-w-xl mx-auto">
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-text-muted absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Semantically search your memories..."
                className="w-full bg-white/[0.04] border border-white/10 rounded-xl pl-9 pr-8 py-2 text-xs text-white placeholder:text-white/30 focus:outline-none focus:border-primary/40"
              />
              {activeSearch && (
                <button
                  type="button"
                  onClick={clearSearch}
                  aria-label="Clear search"
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-text-muted hover:text-white"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
            <button
              type="submit"
              className="px-4 py-2 rounded-xl text-xs font-medium bg-white/5 border border-white/10 text-gray-200 hover:bg-white/10 transition-colors"
            >
              Search
            </button>
          </form>

          {/* Filters */}
          <div className="flex flex-wrap gap-2 mb-8 justify-center">
            {FILTER_OPTIONS.map((opt) => {
              const isSelected = !activeSearch && filter === opt.value;
              return (
                <button
                  key={opt.value ?? "all"}
                  type="button"
                  onClick={() => {
                    if (opt.value !== filter || activeSearch) {
                      setActiveSearch(null);
                      setSearchQuery("");
                      setIsLoading(true);
                      setFilter(opt.value);
                    }
                  }}
                  className={clsx(
                    "px-4 py-1.5 rounded-full text-xs font-semibold transition-all duration-300 border",
                    isSelected
                      ? "bg-primary/20 text-primary border-primary/30 shadow-[0_0_15px_rgba(124,58,237,0.15)]"
                      : "bg-transparent text-text-muted border-white/5 hover:border-white/10 hover:text-white"
                  )}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>

          {/* Memory Grid */}
          {isLoading ? (
            <div className="flex items-center justify-center py-20 text-primary">
              <BrainCircuit className="w-8 h-8 animate-pulse" />
            </div>
          ) : memories.length === 0 ? (
            <div className="text-center py-20">
              <div className="inline-flex items-center justify-center w-16 h-16 rounded-full bg-white/5 text-text-muted mb-4">
                <Sparkles className="w-8 h-8" />
              </div>
              <h3 className="text-lg font-medium text-white">Tabula Rasa</h3>
              <p className="text-text-muted text-sm mt-2">
                {activeSearch
                  ? `No memories matched "${activeSearch}".`
                  : "LYSTRA hasn't learned any memories in this category yet."}
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {memories.map((mem) => {
                const isEditing = editingId === mem.id;
                const label = MEMORY_TYPE_LABELS[mem.memory_type] ?? mem.memory_type;
                const impPct = Math.round((mem.importance ?? 0.5) * 100);
                const confPct =
                  mem.confidence !== undefined ? Math.round(mem.confidence * 100) : null;

                return (
                  <div
                    key={mem.id}
                    className="bg-white/5 border border-white/5 rounded-2xl p-5 hover:bg-white/[0.07] hover:border-white/10 transition-all duration-300 group flex flex-col h-full relative overflow-hidden"
                  >
                    <div className="flex items-center justify-between mb-3 relative z-10 gap-2">
                      {isEditing ? (
                        <select
                          aria-label="Edit memory category"
                          value={editType}
                          onChange={(e) => setEditType(e.target.value as MemoryTypeValue)}
                          className="bg-black/30 border border-white/15 rounded-md px-2 py-0.5 text-[10px] uppercase font-bold tracking-wider text-gray-200 focus:outline-none"
                        >
                          {MEMORY_TYPE_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value} className="bg-[#121620] text-white">
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span
                          className={clsx(
                            "text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded-full",
                            getTypeBadgeClass(mem.memory_type)
                          )}
                        >
                          {label}
                        </span>
                      )}

                      <div className="flex items-center gap-1">
                        {isEditing ? (
                          <>
                            <button
                              type="button"
                              onClick={() => saveEdit(mem.id)}
                              disabled={isSavingEdit || !editContent.trim()}
                              title="Save changes"
                              aria-label="Save changes"
                              className="p-1.5 hover:bg-success/10 text-success rounded-md transition-all disabled:opacity-50"
                            >
                              <Check className="w-4 h-4" />
                            </button>
                            <button
                              type="button"
                              onClick={cancelEdit}
                              title="Cancel edit"
                              aria-label="Cancel edit"
                              className="p-1.5 hover:bg-white/10 text-text-muted hover:text-white rounded-md transition-all"
                            >
                              <X className="w-4 h-4" />
                            </button>
                          </>
                        ) : (
                          <>
                            <button
                              type="button"
                              onClick={() => startEdit(mem)}
                              className="opacity-0 group-hover:opacity-100 p-1.5 hover:bg-white/10 text-text-muted hover:text-white rounded-md transition-all"
                              title="Edit this memory"
                              aria-label="Edit this memory"
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => handleDelete(mem.id)}
                              className="opacity-0 group-hover:opacity-100 p-1.5 hover:bg-error/10 hover:text-error text-text-muted rounded-md transition-all"
                              title="Forget this memory"
                              aria-label="Forget this memory"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </>
                        )}
                      </div>
                    </div>

                    {isEditing ? (
                      <textarea
                        value={editContent}
                        onChange={(e) => setEditContent(e.target.value)}
                        rows={3}
                        aria-label="Edit memory content"
                        className="flex-1 w-full bg-black/25 border border-white/15 rounded-lg p-2 text-sm text-white focus:outline-none focus:border-primary/50 relative z-10 resize-none"
                      />
                    ) : (
                      <p className="text-white text-sm leading-relaxed flex-1 relative z-10">
                        &quot;{mem.content}&quot;
                      </p>
                    )}

                    <div className="mt-4 pt-4 border-t border-white/5 flex items-center justify-between text-[10px] text-text-muted relative z-10 gap-2">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="flex items-center gap-1">
                          <CheckCircle2 className="w-3 h-3 text-success" />
                          Imp: {impPct}%
                        </span>
                        {confPct !== null && <span>Conf: {confPct}%</span>}
                      </div>
                      <div className="shrink-0">Source: {formatSource(mem.source)}</div>
                    </div>

                    {/* Subtle background glow */}
                    <div
                      className={clsx(
                        "absolute -bottom-10 -right-10 w-32 h-32 blur-3xl rounded-full opacity-10 pointer-events-none transition-opacity group-hover:opacity-20",
                        getTypeGlowClass(mem.memory_type)
                      )}
                    ></div>
                  </div>
                );
              })}
            </div>
          )}

        </div>
      </div>
    </div>
  );
}

