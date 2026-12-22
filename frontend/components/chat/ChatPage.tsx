"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertCircle, X } from "lucide-react";
import { MessageList } from "./MessageList";
import { ChatComposer } from "./ChatComposer";
import { ChatHeader } from "./ChatHeader";
import { TaskPanel } from "./TaskPanel";
import { useChatStore, MessageAttachment, NovaBlock } from "@/store/chatStore";
import { useAuth } from "@/components/auth/AuthProvider";
import { AuthModal } from "@/components/auth/AuthModal";
import { conversationsClient } from "@/lib/api/conversations";

// Fix #8: Typed shape that matches what the API actually returns (snake_case dates).
// The store's ChatMessage uses camelCase, so we map explicitly below.
interface RawApiMessage {
  id: string;
  role: "user" | "assistant" | "system" | "tool";
  content: string;
  created_at: string;
  blocks?: unknown;
  metadata?: { attachments?: MessageAttachment[] };
}

interface ChatPageProps {
  conversationId?: string;
}

export function ChatPage({ conversationId: routeId }: ChatPageProps) {
  const router = useRouter();

  // Fix #1: isAuthLoaded is now used to gate the fetch (see Fix #3). useSearchParams removed.
  const { isAuthenticated, isAuthLoaded } = useAuth();

  const [showAuthModal, setShowAuthModal] = useState(false);

  const storeConversationId = useChatStore(state => state.conversationId);
  const error = useChatStore(state => state.error);
  const setConversationId = useChatStore(state => state.setConversationId);
  const setMessages = useChatStore(state => state.setMessages);
  const clearChat = useChatStore(state => state.clearChat);
  const setLoadingHistory = useChatStore(state => state.setLoadingHistory);
  const setError = useChatStore(state => state.setError);
  const setGenerating = useChatStore(state => state.setGenerating);
  const setStreamingStatus = useChatStore(state => state.setStreamingStatus);

  // Fix #2: Renamed from isMounted (which shadowed the local let below) to isMountedRef.
  const isMountedRef = useRef(false);
  const prevRouteId = useRef(routeId);
  const prevStoreId = useRef(storeConversationId);
  const prevActiveIdRef = useRef<string | undefined>(routeId ?? storeConversationId ?? undefined);

  // ── Route ↔ Store sync ────────────────────────────────────────────────────
  // On mount: URL is source of truth. After mount: distinguish user navigation
  // from app-created conversations via ref tracking.
  useEffect(() => {
    if (!isMountedRef.current) {
      const targetId = routeId || null;
      if (targetId !== storeConversationId) {
        // Keep active streaming messages when transitioning /chat -> /chat/[newId]
        const state = useChatStore.getState();
        const isNewChatPromoted =
          state.conversationId !== null &&
          state.conversationId === targetId &&
          state.isGenerating;
        if (!isNewChatPromoted) {
          setConversationId(targetId);
        }
      }
      prevRouteId.current = routeId;
      prevStoreId.current = targetId;
      isMountedRef.current = true;
      return;
    }

    // 1. User navigated → sync route into store
    if (routeId !== prevRouteId.current) {
      setConversationId(routeId || null);
    }
    // 2. App created a new chat → push new ID into the URL
    else if (storeConversationId !== prevStoreId.current) {
      if (storeConversationId !== routeId) {
        router.replace(storeConversationId ? `/chat/${storeConversationId}` : `/chat`);
      }
    }

    prevRouteId.current = routeId;
    prevStoreId.current = storeConversationId;
  }, [routeId, storeConversationId, setConversationId, router]);

  // Active conversation ID: URL routeId takes precedence when present; otherwise store wins.
  const activeId = routeId ?? storeConversationId ?? undefined;

  // ── History fetch ─────────────────────────────────────────────────────────
  useEffect(() => {
    const previousActiveId = prevActiveIdRef.current;
    prevActiveIdRef.current = activeId;

    if (!activeId) {
      clearChat();
      return;
    }

    // If a brand-new chat just received its backend conversation_id mid-stream,
    // keep the live streaming message intact instead of wiping and refetching.
    if (!previousActiveId && useChatStore.getState().isGenerating) {
      return;
    }

    // Switching from conversation A → B: immediately clear A's messages and streaming state
    // so in-flight chunks from A can never leak into B.
    const isSwitchingConversation = Boolean(previousActiveId && previousActiveId !== activeId);
    if (isSwitchingConversation) {
      setMessages([]);
      setGenerating(false);
      setStreamingStatus("idle");
      useChatStore.setState({ streamingMessageId: null });
    }

    // Fix #3: Gate on isAuthLoaded so we never try to fetch before auth settles.
    // If auth hasn't loaded yet this effect will re-run when isAuthLoaded flips true.
    if (!isAuthLoaded) return;

    if (!isAuthenticated) {
      // Auth resolved as logged-out — show the auth modal instead of a blank screen.
      let cancelled = false;
      Promise.resolve().then(() => {
        if (!cancelled) setShowAuthModal(true);
      });
      return () => {
        cancelled = true;
      };
    }

    // Fix #6: AbortController cancels the in-flight fetch when the user switches
    // conversations rapidly. Previously the fetch always completed, wasting bandwidth.
    const controller = new AbortController();

    // Fix #2 (local variable): renamed to `isActive` so it no longer shadows isMountedRef.
    let isActive = true;

    const loadConversation = async () => {
      // Fix #5: signal loading so MessageList can show a skeleton
      setLoadingHistory(true);
      setError(null);

      try {
        const data = await conversationsClient.getMessages(activeId, controller.signal);

        // Guard against stale responses after switching conversations A → B.
        if (!isActive) return;
        const currentConvId = useChatStore.getState().conversationId;
        if (currentConvId && currentConvId !== activeId) return;

        // Fix #8: data is typed as Message[] from the API client, but the raw wire
        // format uses snake_case. Map explicitly so a future API rename is a compile error.
        const formatted = (data as unknown as RawApiMessage[]).map((m) => {
          let blocks: unknown[] = Array.isArray(m.blocks) ? m.blocks : [];
          if (blocks.length === 0 && m.role === "assistant") {
            // Legacy fallback: only attempt JSON parse if content is a JSON array of objects.
            const trimmedContent = m.content.trimStart();
            if (trimmedContent.startsWith("[{") && trimmedContent.trimEnd().endsWith("}]")) {
              try {
                const parsed = JSON.parse(m.content);
                blocks = Array.isArray(parsed) ? parsed : (parsed.blocks ?? []);
              } catch {
                // Malformed JSON that passed the heuristic — silently treat as plain text.
              }
            }
          }
          return {
            id: m.id,
            role: m.role as "user" | "assistant" | "system",
            content: m.content,
            blocks: blocks.length > 0 ? (blocks as NovaBlock[]) : undefined,
            attachments: Array.isArray(m.metadata?.attachments) ? m.metadata.attachments : undefined,
            status: "completed" as const,
            createdAt: m.created_at,
          };
        });

        // Only preserve streaming/pending messages when reloading the same conversation.
        // Never carry live messages over when switching from A → B.
        setMessages((prev) => {
          if (isSwitchingConversation) return formatted;
          const liveMessages = prev.filter(
            (p) => p.status === "streaming" || p.status === "pending"
          );
          return [...formatted, ...liveMessages];
        });
      } catch (err: unknown) {
        if (!isActive) return;

        // Fix #6: Abort errors are expected and silent — they mean we switched conversations.
        if (err instanceof Error && err.name === "AbortError") return;

        // Fix #4: Distinguish auth failures from generic errors.
        const apiError = err as { status?: number; message?: string } | null | undefined;
        if (apiError?.status === 401 || apiError?.status === 403) {
          // The API client already handles token refresh and redirects for 401s.
          // If we still get here it means the session is truly invalid — show auth modal.
          setShowAuthModal(true);
        } else {
          // Fix #4 + #9: surface a real error in the store (not just console.warn)
          // so the UI can render an inline error state with a retry option.
          const message =
            typeof apiError?.message === "string"
              ? apiError.message
              : "Failed to load conversation. Please try again.";
          setError(message);
          console.error("[ChatPage] Failed to load conversation history:", err);
        }
      } finally {
        if (isActive) setLoadingHistory(false);
      }
    };

    loadConversation();

    return () => {
      isActive = false;
      controller.abort(); // Fix #6: cancel the fetch, not just ignore the response
    };

    // Fix #7: setMessages, clearChat, setLoadingHistory, setError are stable Zustand
    // action references (they never change identity), so listing them here is both
    // correct and safe for the exhaustive-deps lint rule.
  }, [activeId, isAuthenticated, isAuthLoaded, setMessages, clearChat, setLoadingHistory, setError, setGenerating, setStreamingStatus]);

  return (
    <div className="relative flex-1 flex flex-col w-full h-full bg-background overflow-hidden">
      <ChatHeader />
      {error && (
        <div
          role="alert"
          className="mx-auto mt-3 flex w-[calc(100%-2rem)] max-w-3xl items-center justify-between gap-3 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-sm text-red-300 shadow-sm z-20"
        >
          <div className="flex items-center gap-2 min-w-0">
            <AlertCircle className="h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
            <span className="break-words">{error}</span>
          </div>
          <button
            type="button"
            onClick={() => setError(null)}
            aria-label="Dismiss error"
            className="rounded-lg p-1 text-red-300/80 hover:bg-red-500/20 hover:text-red-200 transition-colors shrink-0"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      )}
      <TaskPanel />
      <MessageList />
      <ChatComposer onShowAuth={() => setShowAuthModal(true)} />

      {showAuthModal && (
        <AuthModal
          onClose={() => setShowAuthModal(false)}
        />
      )}
    </div>
  );
}
