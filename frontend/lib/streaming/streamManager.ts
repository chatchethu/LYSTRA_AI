import { SSEParser, SSEEvent } from "./sse";
import { tryRefreshToken } from "@/lib/api/client";
import { useChatStore, MessageAttachment } from "@/store/chatStore";

const isNonRetryableStatus = (status?: number): boolean => {
  if (typeof status !== "number") return false;
  return status >= 400 && status < 500 && status !== 408 && status !== 429;
};

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export interface StreamChatClient {
  streamUrl: () => string;
  getStreamHeaders: () => Record<string, string>;
}

export class StreamManager {
  private parser: SSEParser;
  private abortController: AbortController | null = null;
  private currentResponseId: string;
  private conversationId: string | null;
  private chatRequestId: string | null = null;
  private lastEventId: string | null = null;
  private seenEventIds = new Set<string>();
  private isStopped = false;
  private hasAttemptedRefresh = false;

  constructor(conversationId: string | null, responseMessageId: string) {
    this.parser = new SSEParser();
    this.currentResponseId = responseMessageId;
    this.conversationId = conversationId;
  }

  public stop() {
    this.isStopped = true;
    if (this.abortController) {
      this.abortController.abort();
    }
    const store = useChatStore.getState();
    store.setStreamingStatus("idle");
    store.setGenerating(false);
    store.updateMessage(this.currentResponseId, { status: "cancelled", isThinking: false, statusText: null });
  }

  public async startStream(
    userMessage: string,
    chatClient: StreamChatClient,
    retryCount = 0,
    styleModifier?: string | null,
    polishEnglishOnly = false,
    fileIds?: string[],
    userLocation?: string | null,
    attachments?: MessageAttachment[]
  ): Promise<void> {
    if (this.isStopped) return;

    this.abortController = new AbortController();
    let willRetry = false;

    const initialStore = useChatStore.getState();
    if (retryCount === 0 && !this.hasAttemptedRefresh) {
      initialStore.setStreamingStatus("connecting");
      initialStore.setGenerating(true);
    } else if (retryCount > 0) {
      initialStore.setStreamingStatus("reconnecting");
    }

    let clientTimezone = "UTC";
    try {
      clientTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
    } catch {
      clientTimezone = "UTC";
    }

    try {
      const response = await fetch(chatClient.streamUrl(), {
        method: "POST",
        headers: {
          ...chatClient.getStreamHeaders(),
          ...(this.chatRequestId ? { "X-Chat-Request-ID": this.chatRequestId } : {}),
          ...(this.lastEventId ? { "Last-Event-ID": this.lastEventId } : {}),
        },
        body: JSON.stringify({
          message: userMessage,
          conversation_id: this.conversationId,
          stream: true,
          ...(userLocation ? { user_location: userLocation } : {}),
          ...(clientTimezone ? { user_timezone: clientTimezone } : {}),
          ...(fileIds && fileIds.length > 0 ? { file_ids: fileIds } : {}),
          ...(attachments && attachments.length > 0 ? { attachments } : {}),
          ...(styleModifier ? { style_modifier: styleModifier } : {}),
          ...(polishEnglishOnly ? { polish_english_only: true } : {}),
        }),
        credentials: "include",
        signal: this.abortController.signal
      });

      if (this.isStopped) return;

      if (!response.ok) {
        // Attempt silent token refresh once on 401 before giving up.
        if (response.status === 401 && !this.hasAttemptedRefresh && !this.isStopped) {
          this.hasAttemptedRefresh = true;
          const refreshed = await tryRefreshToken();
          if (refreshed && !this.isStopped) {
            willRetry = true;
            return await this.startStream(
              userMessage,
              chatClient,
              retryCount,
              styleModifier,
              polishEnglishOnly,
              fileIds,
              userLocation,
              attachments
            );
          }
        }

        let detail = response.statusText || "Request failed";
        try {
          const errJson = await response.json();
          if (errJson?.detail) {
            detail = typeof errJson.detail === "string" ? errJson.detail : JSON.stringify(errJson.detail);
          }
        } catch {}
        const err = new Error(`Stream connection failed: ${detail}`) as Error & { status?: number };
        err.status = response.status;
        throw err;
      }

      this.chatRequestId = response.headers.get("X-Chat-Request-ID") || this.chatRequestId;

      // If reconnecting without a replay-safe Last-Event-ID, reset partial
      // assistant output so a fresh server replay does not duplicate tokens.
      if (retryCount > 0 && !this.lastEventId) {
        useChatStore.getState().updateMessage(this.currentResponseId, {
          content: "",
          blocks: undefined,
        });
      }

      // Reset parser per connection so partial trailing bytes from a dropped socket don't corrupt frames.
      this.parser = new SSEParser();
      useChatStore.getState().setStreamingStatus("streaming");

      const reader = response.body?.getReader();
      const decoder = new TextDecoder();

      if (!reader) throw new Error("No reader available");

      let isDone = false;

      const processEvents = (events: SSEEvent[]) => {
        for (const event of events) {
          if (this.isStopped) {
            isDone = true;
            return;
          }
          const eventType = event.event || "message";
          // Only replay-safe, server-assigned IDs can be deduplicated. Two
          // ID-less delta events may legitimately contain the same token.
          if (event.id && this.seenEventIds.has(event.id)) {
            continue;
          }
          if (event.id) {
            this.seenEventIds.add(event.id);
            this.lastEventId = event.id;
          }
          if (event.data === "[DONE]") {
            isDone = true;
            return;
          }

          try {
            const data = JSON.parse(event.data) as Record<string, unknown>;
            // Accept both canonical SSE payloads and older {event, payload} envelopes.
            const normalizedType =
              (typeof data.type === "string" && data.type) ||
              (typeof data.event === "string" && data.event) ||
              eventType;
            const payload =
              data.payload && typeof data.payload === "object"
                ? ({
                    ...(data.payload as Record<string, unknown>),
                    ...Object.fromEntries(
                      ["conversation_id", "message_id", "task_id", "request_id"]
                        .filter((key) => data[key] !== undefined)
                        .map((key) => [key, data[key]])
                    ),
                  } as Record<string, unknown>)
                : data;
            this.handleEvent(normalizedType, payload);
          } catch {
            // Ignore malformed JSON chunks within events
          }
        }
      };

      while (!isDone && !this.isStopped) {
        const { done, value } = await reader.read();
        if (done) {
          const finalChunk = decoder.decode();
          if (finalChunk) {
            processEvents(this.parser.parse(finalChunk));
          }
          if (!isDone) {
            processEvents(this.parser.flush());
          }
          break;
        }

        const chunk = decoder.decode(value, { stream: true });
        processEvents(this.parser.parse(chunk));
      }

      // If we finished without reading [DONE], the stream disconnected prematurely.
      // Reconnect with exponential backoff if retry count < 3 and not manually stopped.
      if (!isDone && !this.isStopped && retryCount < 3 && !this.abortController.signal.aborted) {
        console.warn("Stream disconnected unexpectedly, reconnecting...");
        willRetry = true;
        useChatStore.getState().setStreamingStatus("reconnecting");
        await sleep(1000 * Math.pow(2, retryCount));
        if (this.isStopped || this.abortController.signal.aborted) {
          willRetry = false;
          return;
        }
        return await this.startStream(
          userMessage,
          chatClient,
          retryCount + 1,
          styleModifier,
          polishEnglishOnly,
          fileIds,
          userLocation,
          attachments
        );
      }

    } catch (err: unknown) {
      const errorObj = typeof err === "object" && err !== null
        ? (err as { name?: string; status?: number; message?: string })
        : undefined;
      if (errorObj?.name === "AbortError" || this.isStopped) {
        console.log("Stream aborted by user");
        return;
      }

      console.error("Stream error:", err);
      const canRetry = !isNonRetryableStatus(errorObj?.status) && retryCount < 3 && !this.abortController?.signal.aborted;
      if (canRetry) {
        console.warn("Reconnecting due to error...");
        willRetry = true;
        useChatStore.getState().setStreamingStatus("reconnecting");
        await sleep(1000 * Math.pow(2, retryCount));
        if (this.isStopped || this.abortController?.signal.aborted) {
          willRetry = false;
          return;
        }
        return await this.startStream(
          userMessage,
          chatClient,
          retryCount + 1,
          styleModifier,
          polishEnglishOnly,
          fileIds,
          userLocation,
          attachments
        );
      }

      const store = useChatStore.getState();
      store.setError(errorObj?.message || "Stream connection failed.");
      store.updateMessage(this.currentResponseId, { status: "failed", isThinking: false, statusText: null });
      store.setGenerating(false);
      store.setStreamingStatus("error");
    } finally {
      if (willRetry || this.isStopped) return;

      // Always finalize the assistant message and reset isGenerating when stream ends completely.
      const store = useChatStore.getState();
      if (store.error) {
        store.setGenerating(false);
        return;
      }

      if (!this.abortController?.signal.aborted) {
        const msg = store.messages.find(m => m.id === this.currentResponseId);
        if (msg && (msg.status === "streaming" || msg.status === "pending")) {
          store.updateMessage(this.currentResponseId, { status: "completed", isThinking: false, statusText: null });
        }
        store.setGenerating(false);
        store.setStreamingStatus("idle");
      }
    }
  }

  private handleEvent(eventType: string, data: Record<string, unknown>) {
    if (this.isStopped) return;

    const store = useChatStore.getState();
    const messageExists = store.messages.some(m => m.id === this.currentResponseId);

    // Prevent in-flight chunks from leaking if the user navigated to a different conversation.
    if (this.conversationId !== null && store.conversationId !== this.conversationId) {
      return;
    }
    if (!messageExists) {
      return;
    }

    // 1. Ensure conversation ID sync (only for newly created conversations still active in this view)
    const conversationId = typeof data.conversation_id === "string" ? data.conversation_id : undefined;
    if (conversationId && store.conversationId !== conversationId) {
      if (this.conversationId === null) {
        store.setConversationId(conversationId);
        this.conversationId = conversationId;
      } else {
        return;
      }
    }

    // 2. ID Reconciliation
    const nestedPayload = data.payload && typeof data.payload === "object"
      ? (data.payload as Record<string, unknown>)
      : undefined;
    const backendMsgId =
      typeof data.message_id === "string"
        ? data.message_id
        : typeof nestedPayload?.message_id === "string"
          ? nestedPayload.message_id
          : undefined;
    if (backendMsgId && this.currentResponseId !== backendMsgId) {
      // Update ID to canonical backend ID
      store.updateMessage(this.currentResponseId, { id: backendMsgId });
      this.currentResponseId = backendMsgId;
      useChatStore.setState({ streamingMessageId: backendMsgId });
    }

    // 3. Delegate to Canonical Reducer (FE-16)
    store.dispatchStreamEvent(this.currentResponseId, eventType, data);
  }
}
