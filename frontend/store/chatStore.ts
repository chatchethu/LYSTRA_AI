import { create } from "zustand";

export type MessageStatus = "pending" | "streaming" | "completed" | "failed" | "cancelled";
export type MessageRole = "user" | "assistant" | "system";

import { ResponseBlock } from "../types/blocks";
export type NovaBlock = ResponseBlock; // Alias for backward compatibility

export interface MessageAttachment {
  file_id: string;
  filename: string;
  file_type: string;
  file_url: string;
}

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  status: MessageStatus;
  blocks?: NovaBlock[];
  attachments?: MessageAttachment[];
  sources?: unknown[];
  taskId?: string;
  createdAt: string;
  isThinking?: boolean;
  statusText?: string | null;
}

export interface ActiveTaskState {
  id: string;
  goal: string;
  step: number;
  totalSteps: number;
  currentAction: string;
}

export interface ChatState {
  conversationId: string | null;
  messages: ChatMessage[];
  activeTask: ActiveTaskState | null;
  streamingMessageId: string | null;
  streamingStatus: "idle" | "connecting" | "streaming" | "reconnecting" | "error";
  isGenerating: boolean;
  isLoadingHistory: boolean;            // true while fetching past messages for a conversation
  connectionState: "connected" | "disconnected";
  error: string | null;
  regenerateMessageId: string | null;
  regenerateStyleModifier: string | null;
  offlineQueue: string[];
  replyToMessageId: string | null; // Phase 10: Intelligent Composer Reply State

  // Actions
  setConversationId: (id: string | null) => void;
  setReplyToMessageId: (id: string | null) => void;
  enqueueOfflineMessage: (msg: string) => void;
  clearOfflineQueue: () => void;
  setMessages: (messages: ChatMessage[] | ((prev: ChatMessage[]) => ChatMessage[])) => void;
  addMessage: (message: ChatMessage) => void;
  updateMessage: (id: string, updates: Partial<ChatMessage>) => void;
  setGenerating: (isGenerating: boolean) => void;
  setStreamingStatus: (status: ChatState["streamingStatus"]) => void;
  setConnectionState: (state: ChatState["connectionState"]) => void;
  setError: (error: string | null) => void;
  setRegenerateMessageId: (id: string | null, styleModifier?: string | null) => void;
  setActiveTask: (task: ActiveTaskState | null) => void;
  setLoadingHistory: (loading: boolean) => void;
  clearChat: () => void;
  dispatchStreamEvent: (messageId: string, eventType: string, payload: Record<string, unknown>) => void;
}

export const useChatStore = create<ChatState>((set) => ({
  conversationId: null,
  messages: [],
  activeTask: null,
  streamingMessageId: null,
  streamingStatus: "idle",
  isGenerating: false,
  isLoadingHistory: false,
  connectionState: "connected",
  error: null,
  regenerateMessageId: null,
  regenerateStyleModifier: null,
  offlineQueue: [],
  replyToMessageId: null,

  setConversationId: (id) => set({ conversationId: id }),
  setReplyToMessageId: (id) => set({ replyToMessageId: id }),
  enqueueOfflineMessage: (msg) => set((state) => ({ offlineQueue: [...state.offlineQueue, msg] })),
  clearOfflineQueue: () => set({ offlineQueue: [] }),
  setMessages: (update) => set((state) => ({
    messages: typeof update === "function" ? update(state.messages) : update
  })),
  addMessage: (message) => set((state) => ({
    messages: [...state.messages, message]
  })),
  updateMessage: (id, updates) => set((state) => ({
    messages: state.messages.map((m) => (m.id === id ? { ...m, ...updates } : m))
  })),
  setGenerating: (isGenerating) => set({ isGenerating }),
  setStreamingStatus: (status) => set({ streamingStatus: status }),
  setConnectionState: (state) => set({ connectionState: state }),
  setError: (error) => set({ error }),
  setRegenerateMessageId: (id, styleModifier = null) =>
    set({ regenerateMessageId: id, regenerateStyleModifier: styleModifier }),
  setActiveTask: (task) => set({ activeTask: task }),
  setLoadingHistory: (loading) => set({ isLoadingHistory: loading }),
  clearChat: () => set({
    messages: [],
    conversationId: null,
    streamingMessageId: null,
    error: null,
    regenerateMessageId: null,
    regenerateStyleModifier: null,
    offlineQueue: [],
    replyToMessageId: null,
    isGenerating: false,
    streamingStatus: "idle",
    activeTask: null,
    isLoadingHistory: false,
  }),

  dispatchStreamEvent: (messageId, eventType, payload) => {
    set((state) => {
      const msgs = state.messages;
      const msgIndex = msgs.findIndex(m => m.id === messageId);
      if (msgIndex === -1) return state;

      const msg = msgs[msgIndex];
      const updatedMsg = { ...msg };

      switch (eventType) {
        case "message.delta":
        case "message.chunk": {
          // Explicit contract: `delta` is an incremental token to append;
          // `content` / `text` without `delta` is a full content snapshot.
          if (typeof payload?.delta === "string") {
            updatedMsg.content = (updatedMsg.content || "") + payload.delta;
            if (payload.delta) {
              updatedMsg.isThinking = false;
              updatedMsg.statusText = null;
            }
          } else if (typeof payload?.content === "string") {
            updatedMsg.content = payload.content;
            if (payload.content) {
              updatedMsg.isThinking = false;
              updatedMsg.statusText = null;
            }
          } else if (typeof payload?.text === "string") {
            updatedMsg.content = payload.text;
            if (payload.text) {
              updatedMsg.isThinking = false;
              updatedMsg.statusText = null;
            }
          }
          break;
        }
        case "agent.progress": {
          const nextStatus = payload.status ?? payload.content ?? payload.text ?? "";
          updatedMsg.isThinking = true;
          updatedMsg.statusText = nextStatus ? String(nextStatus) : null;
          break;
        }
        case "message.replace":
          updatedMsg.content =
            typeof payload.content === "string" && payload.content
              ? payload.content
              : typeof payload.text === "string"
                ? payload.text
                : "";
          updatedMsg.isThinking = false;
          updatedMsg.statusText = null;
          break;
        case "message.structured":
          updatedMsg.blocks = Array.isArray(payload.blocks) ? (payload.blocks as NovaBlock[]) : [];
          updatedMsg.isThinking = false;
          updatedMsg.statusText = null;
          break;
        case "sources": {
          const sites = Array.isArray(payload.sites)
            ? payload.sites
            : Array.isArray(payload.sources)
              ? payload.sources
              : [];
          if (sites.length > 0) {
            const existingBlocks = (updatedMsg.blocks || []).filter(b => b.type !== "sources");
            updatedMsg.blocks = [
              ...existingBlocks,
              { type: "sources", data: { items: sites } } as NovaBlock,
            ];
            updatedMsg.sources = sites;
          }
          break;
        }
        case "images": {
          const images = Array.isArray(payload.images) ? payload.images : [];
          if (images.length > 0) {
            const withoutImages = (updatedMsg.blocks || []).filter(b => b.type !== "images");
            const sourceIdx = withoutImages.findIndex(b => b.type === "sources");
            const imageBlock = { type: "images", data: { items: images } } as NovaBlock;
            if (sourceIdx === -1) {
              updatedMsg.blocks = [...withoutImages, imageBlock];
            } else {
              updatedMsg.blocks = [
                ...withoutImages.slice(0, sourceIdx),
                imageBlock,
                ...withoutImages.slice(sourceIdx),
              ];
            }
          }
          break;
        }
        case "message.completed":
          // Backend sends final content here too
          if (typeof payload.content === "string" && payload.content && !updatedMsg.content) {
            updatedMsg.content = payload.content;
          }
          updatedMsg.status = "completed";
          updatedMsg.isThinking = false;
          updatedMsg.statusText = null;
          break;
        case "agent.thinking":
          // Update thinking status but don't change content
          updatedMsg.isThinking = true;
          break;
        case "run.completed":
          // Ensure message is finalized
          updatedMsg.status = "completed";
          updatedMsg.isThinking = false;
          updatedMsg.statusText = null;
          break;
        case "run.failed":
          updatedMsg.status = "failed";
          updatedMsg.isThinking = false;
          updatedMsg.statusText = null;
          break;
        default:
          return state; // No-op for unknown events
      }

      const newMessages = [...msgs];
      newMessages[msgIndex] = updatedMsg;
      return { messages: newMessages };
    });
  }
}));

// Cross-tab synchronization
if (typeof window !== "undefined" && typeof BroadcastChannel !== "undefined") {
  const channel = new BroadcastChannel("nova_chat_sync");
  let applyingRemoteSync = false;

  // Listen for changes from other tabs without forcibly wiping or switching an active chat.
  channel.onmessage = (event) => {
    const { type, payload } = event.data || {};
    const currentState = useChatStore.getState();

    applyingRemoteSync = true;
    try {
      if (type === "SYNC_CONVERSATION_ID") {
        const isTabIdleAndEmpty =
          !currentState.isGenerating &&
          currentState.conversationId === null &&
          currentState.messages.length === 0;
        if (isTabIdleAndEmpty && typeof payload === "string" && payload) {
          useChatStore.setState({ conversationId: payload });
        }
      } else if (type === "SYNC_ACTIVE_TASK") {
        if (!currentState.isGenerating) {
          useChatStore.setState({ activeTask: payload ?? null });
        }
      }
    } finally {
      applyingRemoteSync = false;
    }
  };

  // Subscribe to local state changes to broadcast to other tabs
  useChatStore.subscribe((state, prevState) => {
    if (applyingRemoteSync) return;
    if (state.conversationId !== prevState.conversationId) {
      channel.postMessage({ type: "SYNC_CONVERSATION_ID", payload: state.conversationId });
    }
    if (state.activeTask?.id !== prevState.activeTask?.id) {
      channel.postMessage({ type: "SYNC_ACTIVE_TASK", payload: state.activeTask });
    }
  });
}
