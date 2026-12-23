"use client";

import { useState, useRef, useEffect, useCallback, KeyboardEvent, ChangeEvent } from "react";
import { useChatStore, MessageAttachment } from "@/store/chatStore";
import { getApiUrl } from "@/lib/api/client";
import { StreamManager } from "@/lib/streaming/streamManager";
import { ArrowUp, Square, Plus, X, MessageSquareReply, UploadCloud } from "lucide-react";
import { useAuth } from "@/components/auth/AuthProvider";
import { useToast } from "@/components/ui/ToastContext";
import { safeRandomUUID } from "@/lib/utils/uuid";
import { FileAttachment, type AttachedFile } from "./FileAttachment";

interface FileUploadResponse {
  file_id: string;
  filename?: string;
  type?: string;
  status?: string;
  file_url?: string;
  page_count?: number | null;
  error?: string | null;
}

function detectUserLocation(): string {
  if (typeof window === "undefined") return "";
  try {
    const saved = localStorage.getItem("lystra_user_location");
    if (saved && saved.trim()) return saved.trim();
  } catch {
    // Ignore storage access errors (e.g. private mode or blocked storage)
  }
  return "";
}

const ALLOWED_ATTACHMENT_EXT = ".jpg,.jpeg,.png,.webp,.pdf,.doc,.docx,.txt,.md,.csv,.json,.py,.js,.ts";
const ALLOWED_ATTACHMENT_EXT_SET = new Set(ALLOWED_ATTACHMENT_EXT.split(","));
const FILE_SUGGESTION_CHIPS = [
  "Summarize key points",
  "Extract action items",
  "Explain simply",
];
const STARTER_CHIPS = [
  { label: "Today's Weather", prompt: "What is the weather today?" },
  { label: "Draft an Email", prompt: "Help me draft a concise professional email." },
  { label: "Latest Tech News", prompt: "What are the latest tech news headlines today?" },
];

interface ChatComposerProps {
  onShowAuth: () => void;
}

export function ChatComposer({ onShowAuth }: ChatComposerProps) {
  const [input, setInput] = useState("");
  const [showMentions, setShowMentions] = useState(false);
  const [mentionQuery, setMentionQuery] = useState("");
  const [attachments, setAttachments] = useState<AttachedFile[]>([]);
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const dragCounterRef = useRef(0);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const streamManagerRef = useRef<StreamManager | null>(null);
  const isSendingRef = useRef(false);
  const isMountedRef = useRef(true);
  const uploadControllersRef = useRef<Set<AbortController>>(new Set());

  const { isAuthenticated, user } = useAuth();
  const { showErrorToast } = useToast();

  const conversationId = useChatStore(state => state.conversationId);
  const isGenerating = useChatStore(state => state.isGenerating);
  const addMessage = useChatStore(state => state.addMessage);
  const messages = useChatStore(state => state.messages);
  const regenerateMessageId = useChatStore(state => state.regenerateMessageId);
  const regenerateStyleModifier = useChatStore(state => state.regenerateStyleModifier);
  const setRegenerateMessageId = useChatStore(state => state.setRegenerateMessageId);
  const replyToMessageId = useChatStore(state => state.replyToMessageId);
  const setReplyToMessageId = useChatStore(state => state.setReplyToMessageId);
  const replyMessage = messages.find(m => m.id === replyToMessageId);

  // Clear pending attachments when switching or starting a new conversation
  const [prevConversationId, setPrevConversationId] = useState(conversationId);
  if (prevConversationId !== conversationId) {
    setPrevConversationId(conversationId);
    setAttachments([]);
  }

  // Auto-resize textarea smoothly (1 line up to 6 lines / 180px)
  useEffect(() => {
    if (inputRef.current) {
      inputRef.current.style.height = "auto";
      inputRef.current.style.height = `${Math.min(inputRef.current.scrollHeight, 180)}px`;
    }
  }, [input]);

  // Phase 19: Offline Queue Recovery (read fresh store state to avoid stale closures)
  const clearOfflineQueue = useChatStore(state => state.clearOfflineQueue);

  const executeStream = useCallback(async (
    userMessage: string,
    styleModifier?: string | null,
    fileIds?: string[],
    attachmentMeta?: MessageAttachment[]
  ) => {
    // FE-16: Prevent double-execution synchronously
    if (useChatStore.getState().isGenerating) return;
    useChatStore.getState().setGenerating(true);

    const tempAssistantId = safeRandomUUID();
    const activeConvId = useChatStore.getState().conversationId;

    // FE-13: Assistant Placeholder
    addMessage({
      id: tempAssistantId,
      role: "assistant",
      content: "",
      status: "streaming",
      isThinking: true,
      createdAt: new Date().toISOString()
    });

    try {
      const { chatClient } = await import("@/lib/api/chat");

      const manager = new StreamManager(activeConvId, tempAssistantId);
      streamManagerRef.current = manager;

      await manager.startStream(
        userMessage,
        chatClient,
        0,
        styleModifier,
        false,
        fileIds,
        user?.default_location || detectUserLocation(),
        attachmentMeta
      );
    } catch (e: unknown) {
      console.error(e);
      const store = useChatStore.getState();
      store.setError(e instanceof Error && e.message ? e.message : "Failed to start response stream.");
      store.updateMessage(tempAssistantId, { status: "failed", isThinking: false });
      store.setGenerating(false);
      store.setStreamingStatus("error");
    } finally {
      streamManagerRef.current = null;
    }
  }, [addMessage, user]);

  useEffect(() => {
    const handleOnline = async () => {
      const queued = useChatStore.getState().offlineQueue;
      if (queued && queued.length > 0) {
        clearOfflineQueue();
        for (const msg of queued) {
          await executeStream(msg);
        }
      }
    };

    window.addEventListener('online', handleOnline);
    return () => window.removeEventListener('online', handleOnline);
  }, [clearOfflineQueue, executeStream]);

  // Handle Regeneration
  useEffect(() => {
    if (regenerateMessageId && !isGenerating) {
      const idx = messages.findIndex(m => m.id === regenerateMessageId);
      if (idx > 0) {
        // Find the user message before this assistant message
        let userMsg = null;
        for (let i = idx - 1; i >= 0; i--) {
          if (messages[i].role === "user") {
            userMsg = messages[i];
            break;
          }
        }

        if (userMsg) {
          const styleMod = regenerateStyleModifier;
          setRegenerateMessageId(null, null);
          executeStream(userMsg.content, styleMod);
        }
      }
      setRegenerateMessageId(null, null);
    }
  }, [regenerateMessageId, regenerateStyleModifier, isGenerating, messages, setRegenerateMessageId, executeStream]);

  // Listen to suggestions from MessageList
  useEffect(() => {
    const handleSuggest = (e: Event) => {
      const detail = (e as CustomEvent<string>).detail;
      setInput(detail);
      if (inputRef.current) {
        inputRef.current.focus();
      }
    };
    window.addEventListener("lystra-suggest", handleSuggest);
    return () => window.removeEventListener("lystra-suggest", handleSuggest);
  }, []);

  const readyAttachments = attachments.filter(att => att.status === "ready");
  const isUploading = attachments.some(att => att.status === "uploading");
  const canSend = !isGenerating && !isUploading && (input.trim().length > 0 || readyAttachments.length > 0);

  const toAttachmentMeta = (items: AttachedFile[]): MessageAttachment[] =>
    items.map(att => ({
      file_id: att.file_id,
      filename: att.filename,
      file_type: att.type,
      file_url: att.file_url || `${getApiUrl()}/api/v1/files/view/${att.file_id}`,
    }));

  const enqueueOfflineMessage = useChatStore(state => state.enqueueOfflineMessage);

  const handleSend = async () => {
    // Prevent double-Enter race synchronously
    if (isSendingRef.current || !canSend || useChatStore.getState().isGenerating) return;
    isSendingRef.current = true;

    try {
      if (!isAuthenticated) {
        const stored = localStorage.getItem("nova_guest_count") || "0";
        const count = parseInt(stored, 10);
        if (count >= 4) {
          onShowAuth();
          return;
        }
        localStorage.setItem("nova_guest_count", (count + 1).toString());
      }

      const userMessage = input.trim();
      const attachedFileIds = readyAttachments.map(att => att.file_id);
      const attachmentMeta = toAttachmentMeta(readyAttachments);
      setInput("");
      setAttachments([]);
      setReplyToMessageId(null);

      // Phase 19: Offline Experience
      const isOnline = typeof window !== 'undefined' && window.navigator.onLine;

      const tempUserId = safeRandomUUID();
      addMessage({
        id: tempUserId,
        role: "user",
        content: userMessage,
        attachments: attachmentMeta.length > 0 ? attachmentMeta : undefined,
        status: isOnline ? "completed" : "pending",
        createdAt: new Date().toISOString()
      });

      if (!isOnline) {
        if (userMessage) enqueueOfflineMessage(userMessage);
        return; // Stop here, message is queued in local state
      }

      await executeStream(userMessage, null, attachedFileIds, attachmentMeta);
    } finally {
      isSendingRef.current = false;
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void handleSend();
    }
  };

  const handleStop = () => {
    if (streamManagerRef.current) {
      streamManagerRef.current.stop();
    }
  };

  useEffect(() => {
    const onExternalStop = () => {
      if (streamManagerRef.current) {
        streamManagerRef.current.stop();
      }
    };
    window.addEventListener("lystra-stop-stream", onExternalStop);
    return () => window.removeEventListener("lystra-stop-stream", onExternalStop);
  }, []);

  // Listen to edit-and-resend events from UserMessage pencil button
  useEffect(() => {
    const handleEditSend = async (e: Event) => {
      const detail = (e as CustomEvent<{ messageId: string; content: string }>).detail;
      if (!detail?.content?.trim() || useChatStore.getState().isGenerating) return;
      if (!isAuthenticated) {
        onShowAuth();
        return;
      }
      const trimmed = detail.content.trim();
      const store = useChatStore.getState();
      const currentMessages = store.messages;
      const idx = currentMessages.findIndex((m) => m.id === detail.messageId);
      if (idx === -1) return;
      const originalAttachments = currentMessages[idx].attachments;
      const activeConvId = store.conversationId;
      const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

      // Truncate orphaned messages in Postgres BEFORE sending the edited prompt so backend history stays clean
      if (activeConvId && uuidRe.test(activeConvId) && uuidRe.test(detail.messageId)) {
        try {
          const { conversationsClient } = await import("@/lib/api/conversations");
          try {
            await conversationsClient.truncateMessagesFrom(activeConvId, detail.messageId);
          } catch (firstErr: unknown) {
            const status = (firstErr as { status?: number })?.status;
            // Newly sent messages carry a client-side temp UUID until reload; resolve the real DB id if 404
            if (status === 404) {
              const dbMsgs = await conversationsClient.getMessages(activeConvId);
              const originalContent = (currentMessages[idx].content || "").trim();
              const byIdx =
                dbMsgs[idx]?.role === "user" && (dbMsgs[idx]?.content || "").trim() === originalContent
                  ? dbMsgs[idx]
                  : null;
              const byContent =
                byIdx ||
                [...dbMsgs]
                  .reverse()
                  .find((m) => m.role === "user" && (m.content || "").trim() === originalContent);
              if (!byContent?.id) {
                throw firstErr;
              }
              await conversationsClient.truncateMessagesFrom(activeConvId, byContent.id);
            } else {
              throw firstErr;
            }
          }
        } catch (err) {
          console.error("Failed to truncate conversation history:", err);
          showErrorToast("Could not update conversation history. Please try again.");
          return;
        }
      }

      const branched = [
        ...currentMessages.slice(0, idx),
        {
          ...currentMessages[idx],
          id: safeRandomUUID(),
          content: trimmed,
          status: "completed" as const,
          createdAt: new Date().toISOString(),
        },
      ];
      store.setMessages(branched);
      const fileIds = (originalAttachments || []).map((a) => a.file_id);
      await executeStream(trimmed, null, fileIds, originalAttachments);
    };
    window.addEventListener("lystra-edit-send", handleEditSend);
    return () => window.removeEventListener("lystra-edit-send", handleEditSend);
  }, [isAuthenticated, onShowAuth, conversationId, executeStream, showErrorToast]);

  const uploadSingleFile = useCallback(async (file: File) => {
    if (!isAuthenticated) {
      onShowAuth();
      return;
    }

    const ext = file.name.includes(".") ? `.${file.name.split(".").pop()?.toLowerCase()}` : "";
    if (!ALLOWED_ATTACHMENT_EXT_SET.has(ext)) {
      showErrorToast("Unsupported file type. Allowed: PDF, DOCX, DOC, TXT, MD, CSV, JSON, code, or JPG/PNG/WEBP.");
      return;
    }
    if (file.size > 50 * 1024 * 1024) {
      showErrorToast("File is too large. Maximum is 50 MB.");
      return;
    }

    const tempId = `temp-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    const fileType: AttachedFile["type"] =
      file.type.startsWith("image/") || [".jpg", ".jpeg", ".png", ".webp"].includes(ext) ? "image" :
      file.type === "application/pdf" || ext === ".pdf" ? "pdf" : "document";

    setAttachments(prev => [
      ...prev,
      { file_id: tempId, filename: file.name, type: fileType, status: "uploading" },
    ]);

    const controller = new AbortController();
    uploadControllersRef.current.add(controller);

    try {
      const formData = new FormData();
      formData.append("file", file);
      const { filesClient } = await import("@/lib/api/files");
      const res = (await filesClient.upload(formData, controller.signal)) as FileUploadResponse;

      if (!isMountedRef.current || controller.signal.aborted) return;

      setAttachments(prev =>
        prev.map(item =>
          item.file_id === tempId
            ? {
                file_id: res.file_id,
                filename: res.filename || file.name,
                type: (res.type as AttachedFile["type"]) || fileType,
                status: res.status === "ready" ? "ready" : res.status === "failed" ? "failed" : "uploading",
                file_url: res.file_url || `${getApiUrl()}/api/v1/files/view/${res.file_id}`,
                page_count: res.page_count ?? undefined,
                error: res.error ?? undefined,
              }
            : item
        )
      );
    } catch (err: unknown) {
      const errObj = err as { name?: string; message?: string } | null | undefined;
      if (!isMountedRef.current || controller.signal.aborted || errObj?.name === "AbortError") return;
      setAttachments(prev =>
        prev.map(item =>
          item.file_id === tempId
            ? {
                ...item,
                status: "failed",
                error: errObj?.message || "Upload failed — please try again",
              }
            : item
        )
      );
    } finally {
      uploadControllersRef.current.delete(controller);
    }
  }, [isAuthenticated, onShowAuth, showErrorToast]);

  // Full-window drag-and-drop zone for PDF, DOCX, TXT, CSV, code, and images
  useEffect(() => {
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types || []).includes("Files");
    const onDragEnter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      dragCounterRef.current += 1;
      setIsDraggingFile(true);
    };
    const onDragOver = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
    };
    const onDragLeave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      dragCounterRef.current = Math.max(0, dragCounterRef.current - 1);
      if (dragCounterRef.current === 0) setIsDraggingFile(false);
    };
    const onDrop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      dragCounterRef.current = 0;
      setIsDraggingFile(false);
      const files = Array.from(e.dataTransfer?.files || []);
      if (files.length > 0) {
        files.slice(0, 3).forEach((f) => { void uploadSingleFile(f); });
      }
    };
    window.addEventListener("dragenter", onDragEnter);
    window.addEventListener("dragover", onDragOver);
    window.addEventListener("dragleave", onDragLeave);
    window.addEventListener("drop", onDrop);
    return () => {
      window.removeEventListener("dragenter", onDragEnter);
      window.removeEventListener("dragover", onDragOver);
      window.removeEventListener("dragleave", onDragLeave);
      window.removeEventListener("drop", onDrop);
    };
  }, [uploadSingleFile]);

  const handleFileSelect = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    e.target.value = "";
    await uploadSingleFile(file);
  };

  const handleRemoveAttachment = async (att: AttachedFile) => {
    setAttachments(prev => prev.filter(item => item.file_id !== att.file_id));
    if (!att.file_id.startsWith("temp-")) {
      try {
        const { filesClient } = await import("@/lib/api/files");
        await filesClient.remove(att.file_id);
      } catch {
        // Ignore cleanup failure for already-removed files
      }
    }
  };

  const handleQuickPrompt = async (promptText: string) => {
    if (useChatStore.getState().isGenerating || isUploading) return;
    const attachedFileIds = readyAttachments.map(att => att.file_id);
    const attachmentMeta = toAttachmentMeta(readyAttachments);
    setAttachments([]);
    setReplyToMessageId(null);
    addMessage({
      id: safeRandomUUID(),
      role: "user",
      content: promptText,
      attachments: attachmentMeta.length > 0 ? attachmentMeta : undefined,
      status: "completed",
      createdAt: new Date().toISOString(),
    });
    await executeStream(promptText, null, attachedFileIds, attachmentMeta);
  };

  useEffect(() => {
    isMountedRef.current = true;
    const uploadControllers = uploadControllersRef.current;
    return () => {
      isMountedRef.current = false;
      uploadControllers.forEach(controller => controller.abort());
      uploadControllers.clear();
    };
  }, []);

  return (
    <>
      {isDraggingFile && (
        <div
          aria-live="polite"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm pointer-events-none"
        >
          <div className="flex flex-col items-center gap-3 rounded-3xl border-2 border-dashed border-blue-400/70 bg-[#111827]/90 px-12 py-10 shadow-2xl">
            <UploadCloud size={40} className="text-blue-400" />
            <p className="text-lg font-semibold text-white">Drop files to attach</p>
            <p className="text-xs text-gray-400">PDF, DOCX, TXT, CSV, code, or images (max 50 MB)</p>
          </div>
        </div>
      )}
      <div className="absolute bottom-0 left-0 w-full bg-gradient-to-t from-background via-background/95 to-transparent pt-12 pb-6 px-4 z-20">
        <div className="max-w-3xl mx-auto relative flex flex-col gap-2">
          <div className="w-full bg-[#111827]/80 backdrop-blur-xl border border-white/10 rounded-2xl shadow-2xl shadow-black/40 flex flex-col focus-within:border-blue-400/50 focus-within:ring-2 focus-within:ring-blue-500/20 transition-all">
          {/* Phase 10: Mention Suggestions */}
          {showMentions && (
            <div className="absolute bottom-full mb-2 left-4 w-64 bg-[var(--bg-elevated)] border border-[var(--border-strong)] rounded-[var(--radius-md)] shadow-[var(--shadow-elevated)] overflow-hidden z-50 animate-fadeIn">
              <div className="px-3 py-2 text-xs font-semibold text-[var(--text-tertiary)] bg-[var(--bg-surface)] border-b border-[var(--border-subtle)] uppercase tracking-wider">
                Mention Agents
              </div>
              <div className="flex flex-col p-1">
                {['lystra', 'research', 'web']
                  .filter(m => m.includes(mentionQuery))
                  .map((mention, i) => (
                    <button
                      key={i}
                      onClick={() => {
                        const words = input.split(" ");
                        words.pop();
                        setInput([...words, `@${mention} `].join(" ").trimStart());
                        setShowMentions(false);
                        inputRef.current?.focus();
                      }}
                      className="flex items-center gap-2 px-3 py-2 text-sm text-[var(--text-primary)] hover:bg-[var(--bg-surface)] rounded-md transition-colors text-left"
                    >
                      <div className="w-5 h-5 rounded-full bg-primary/20 flex items-center justify-center text-primary font-bold text-[10px]">
                        {mention[0].toUpperCase()}
                      </div>
                      <span>@{mention}</span>
                    </button>
                  ))}
                {['lystra', 'research', 'web'].filter(m => m.includes(mentionQuery)).length === 0 && (
                  <div className="px-3 py-4 text-xs text-center text-[var(--text-tertiary)]">No agents found</div>
                )}
              </div>
            </div>
          )}

          {/* Phase 10: Reply Preview */}
          {replyMessage && (
            <div className="flex items-center justify-between px-4 py-2 bg-[var(--bg-surface)] border-b border-[var(--border-subtle)] rounded-t-[var(--radius-lg)]">
              <div className="flex items-center gap-2 text-xs text-[var(--text-secondary)] truncate">
                <MessageSquareReply size={14} className="shrink-0" />
                <span className="font-medium shrink-0">Replying to {replyMessage.role === 'user' ? 'yourself' : 'LYSTRA'}</span>
                <span className="truncate opacity-70">: {replyMessage.content}</span>
              </div>
              <button onClick={() => setReplyToMessageId(null)} className="p-1 shrink-0 rounded-full hover:bg-[var(--bg-base)] text-[var(--text-tertiary)] hover:text-[var(--text-primary)] transition-colors">
                <X size={14} />
              </button>
            </div>
          )}

          {/* Attachments Preview & Starter Quick Prompts */}
          {attachments.length > 0 && (
            <div className="flex flex-col gap-2 px-4 pt-3 pb-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] rounded-t-[var(--radius-lg)]">
              <div className="flex flex-wrap gap-2">
                {attachments.map((att) => (
                  <FileAttachment
                    key={att.file_id}
                    file={att}
                    onRemove={() => handleRemoveAttachment(att)}
                  />
                ))}
              </div>
              {attachments.some(att => att.status === "ready") && (
                <div className="flex flex-wrap items-center gap-1.5">
                  {FILE_SUGGESTION_CHIPS.map((chip) => (
                    <button
                      key={chip}
                      type="button"
                      onClick={() => handleQuickPrompt(chip)}
                      disabled={isGenerating}
                      className="px-2.5 py-1 rounded-full text-[11px] font-medium bg-primary/10 hover:bg-primary/20 text-primary border border-primary/25 transition-colors disabled:opacity-50"
                    >
                      {chip}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="flex items-end w-full min-h-[50px] p-1">
            <input
              ref={fileInputRef}
              type="file"
              accept={ALLOWED_ATTACHMENT_EXT}
              className="hidden"
              aria-label="Choose attachment file"
              onChange={handleFileSelect}
            />
            <button
              type="button"
              onClick={() => {
                if (!isAuthenticated) {
                  onShowAuth();
                  return;
                }
                fileInputRef.current?.click();
              }}
              aria-label="Add attachment"
              className="mb-1 p-2.5 text-text-secondary hover:text-primary transition-colors shrink-0 rounded-xl hover:bg-white/[0.04] focus:ring-2 focus:ring-primary outline-none"
              title="Add attachment"
            >
              <Plus size={20} />
            </button>

              <textarea
                ref={inputRef}
                value={input}
                onChange={(e) => {
                  const val = e.target.value;
                  setInput(val);

                  // Phase 10: Mention Suggestions
                  const lastWord = val.split(" ").pop();
                  if (lastWord?.startsWith("@")) {
                    setShowMentions(true);
                    setMentionQuery(lastWord.slice(1).toLowerCase());
                  } else {
                    setShowMentions(false);
                  }
                }}
                onKeyDown={handleKeyDown}
                placeholder="Ask LYSTRA anything..."
                aria-label="Message input"
                className="flex-1 max-h-[180px] bg-transparent border-0 resize-none outline-none text-text-primary px-2 py-3 custom-scrollbar text-body font-body"
                rows={1}
              />

              <div className="shrink-0 p-1 flex items-center gap-1.5">
                {isGenerating ? (
                  <button
                    type="button"
                    onClick={handleStop}
                    aria-label="Stop generating"
                    title="Stop generation"
                    className="w-9 h-9 rounded-xl bg-white/10 border border-white/15 flex items-center justify-center text-white hover:bg-rose-500/20 hover:border-rose-400/50 hover:text-rose-300 transition-colors animate-pulse focus:ring-2 focus:ring-rose-400/50 outline-none"
                  >
                    <Square size={14} fill="currentColor" />
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={handleSend}
                    disabled={!canSend}
                    aria-label="Send message"
                    title="Send message"
                    className="w-9 h-9 rounded-xl bg-primary flex items-center justify-center text-white disabled:opacity-40 disabled:cursor-not-allowed hover:bg-primary/90 transition-colors focus:ring-2 focus:ring-primary/50 outline-none"
                  >
                    <ArrowUp size={18} />
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
        {messages.length <= 2 && attachments.length === 0 && !isGenerating && (
          <div className="flex flex-wrap items-center justify-center gap-2 -mt-1">
            {STARTER_CHIPS.map((chip) => (
              <button
                key={chip.label}
                type="button"
                onClick={() => handleQuickPrompt(chip.prompt)}
                className="px-3 py-1.5 rounded-full text-xs font-medium bg-white/[0.04] hover:bg-white/[0.09] text-text-secondary hover:text-text-primary border border-white/10 hover:border-primary/40 transition-colors"
              >
                {chip.label}
              </button>
            ))}
          </div>
        )}
        <div className="text-center text-xs text-text-muted/70 font-medium tracking-wide flex flex-wrap items-center justify-center gap-x-2 gap-y-1">
          <span>LYSTRA AI can make mistakes. Verify critical information.</span>
          <span aria-hidden="true">·</span>
          <a href="/privacy" className="hover:text-text-secondary underline underline-offset-2 transition-colors">
            Privacy Policy
          </a>
          <span aria-hidden="true">·</span>
          <a href="/terms" className="hover:text-text-secondary underline underline-offset-2 transition-colors">
            Terms of Use
          </a>
        </div>
      </div>
    </>
  );
}
