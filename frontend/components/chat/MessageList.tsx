"use client";

import { useChatStore } from "@/store/chatStore";
import { conversationsClient } from "@/lib/api/conversations";
import { UserMessage } from "./UserMessage";
import { AssistantMessage } from "./AssistantMessage";
import { useEffect, useRef, useState, useMemo, useSyncExternalStore } from "react";
import { ArrowDown, FileText, GraduationCap, Sparkles, Languages } from "lucide-react";
import { motion } from "framer-motion";

const subscribeGreeting = () => () => {};
function getGreetingSnapshot(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}
const getServerGreetingSnapshot = () => "Welcome";

export function MessageList() {
  const messages = useChatStore(state => state.messages);
  const streamingStatus = useChatStore(state => state.streamingStatus);
  const isGenerating = useChatStore(state => state.isGenerating);
  const isLoadingHistory = useChatStore(state => state.isLoadingHistory);
  const bottomRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  
  const [isAutoScrollPaused, setIsAutoScrollPaused] = useState(false);
  const [visibleCount, setVisibleCount] = useState(50); // Phase 31: Virtualization/Lazy Loading
  // Compute time-of-day greeting strictly on the client to avoid SSR hydration mismatches.
  const greeting = useSyncExternalStore(
    subscribeGreeting,
    getGreetingSnapshot,
    getServerGreetingSnapshot
  );
  const rafScrollRef = useRef<number | null>(null);
  const setRegenerateMessageId = useChatStore(state => state.setRegenerateMessageId);
  const setReplyToMessageId = useChatStore(state => state.setReplyToMessageId);
  const updateMessage = useChatStore(state => state.updateMessage);

  const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  const handleSaveDraft = (messageId: string, updatedText: string) => {
    updateMessage(messageId, { content: updatedText });
    if (UUID_RE.test(messageId)) {
      conversationsClient.updateMessage(messageId, updatedText).catch((err) => {
        console.error("Failed to persist draft edit:", err);
      });
    }
  };

  const handleScroll = () => {
    if (!scrollContainerRef.current) return;
    
    const { scrollTop, scrollHeight, clientHeight } = scrollContainerRef.current;
    
    // Lazy load older messages when scrolling up
    if (scrollTop < 200 && visibleCount < messages.length) {
      setVisibleCount(prev => Math.min(prev + 50, messages.length));
    }
    
    const distanceToBottom = scrollHeight - scrollTop - clientHeight;
    
    // If the user scrolls up more than 80px from bottom, pause auto-scroll
    setIsAutoScrollPaused(distanceToBottom > 80);
  };

  // Throttled smart auto-scroll (only snaps when near bottom; avoids scrollIntoView thrash per token)
  useEffect(() => {
    if (isAutoScrollPaused || !scrollContainerRef.current) return;
    if (rafScrollRef.current !== null) return;
    rafScrollRef.current = window.requestAnimationFrame(() => {
      rafScrollRef.current = null;
      const el = scrollContainerRef.current;
      if (el) {
        el.scrollTop = el.scrollHeight;
      }
    });
  }, [messages, isAutoScrollPaused]);

  useEffect(() => () => {
    if (rafScrollRef.current !== null) {
      window.cancelAnimationFrame(rafScrollRef.current);
    }
  }, []);

  const jumpToBottom = () => {
    setIsAutoScrollPaused(false);
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  const groupedMessages = useMemo(() => {
    return messages.map((msg, index) => {
      const prevMsg = messages[index - 1];
      const nextMsg = messages[index + 1];
      
      const isGroupStart = !prevMsg || prevMsg.role !== msg.role;
      const isGroupEnd = !nextMsg || nextMsg.role !== msg.role;
      
      return { ...msg, isGroupStart, isGroupEnd };
    });
  }, [messages]);

  const hiddenCount = Math.max(0, groupedMessages.length - visibleCount);
  const visibleMessages = useMemo(
    () => (hiddenCount > 0 ? groupedMessages.slice(hiddenCount) : groupedMessages),
    [groupedMessages, hiddenCount]
  );

  const lastAssistantId = useMemo(() => {
    for (let idx = groupedMessages.length - 1; idx >= 0; idx--) {
      if (groupedMessages[idx].role !== "user") {
        return groupedMessages[idx].id;
      }
    }
    return null;
  }, [groupedMessages]);

  // Show skeleton while history is loading to avoid a flash of the empty-state greeting
  if (isLoadingHistory && messages.length === 0) {
    return (
      <div
        className="flex-1 overflow-y-auto w-full custom-scrollbar pt-8 pb-32"
        aria-busy="true"
        aria-label="Loading conversation history"
      >
        <div className="max-w-3xl mx-auto px-4 flex flex-col gap-6">
          {[80, 55, 90].map((width, i) => (
            <div key={i} className={`flex ${i % 2 === 0 ? "justify-end" : "justify-start"}`}>
              <div
                className="h-10 rounded-2xl bg-white/5 animate-pulse"
                style={{ width: `${width}%` }}
              />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (messages.length === 0) {
    const suggestions = [
      {
        title: "Draft an SOP for my Master's",
        desc: "Structure and write a compelling Statement of Purpose",
        icon: GraduationCap,
      },
      {
        title: "Summarize a PDF document",
        desc: "Drop or attach a PDF, DOCX, or TXT file to analyze",
        icon: FileText,
      },
      {
        title: "Check today's AI breakthroughs",
        desc: "Live web research with verified source citations",
        icon: Sparkles,
      },
      {
        title: "Practice fluent English",
        desc: "Improve speaking, writing, and natural phrasing",
        icon: Languages,
      },
    ];

    const handleSuggest = (text: string) => {
      window.dispatchEvent(new CustomEvent("lystra-suggest", { detail: text }));
    };

    return (
      <div className="flex-1 flex flex-col items-center justify-center text-text-primary px-4 pb-28 mt-6">
        <div className="w-12 h-12 rounded-2xl border border-white/10 bg-gradient-to-br from-blue-500/20 to-purple-500/20 flex items-center justify-center text-blue-400 mb-6 shadow-lg shadow-blue-500/10">
          <Sparkles className="w-6 h-6" />
        </div>
        <h1 className="font-heading text-3xl sm:text-4xl font-bold mb-2 tracking-tight text-center bg-clip-text text-transparent bg-gradient-to-br from-white to-white/60">
          {greeting}.
        </h1>
        <p className="text-text-secondary text-base sm:text-lg mb-10 text-center max-w-md">
          How can we move your work forward?
        </p>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 w-full max-w-2xl">
          {suggestions.map((s, i) => {
            const Icon = s.icon;
            return (
              <button
                key={i}
                type="button"
                onClick={() => handleSuggest(s.title)}
                className="text-left p-4 rounded-2xl bg-white/[0.03] border border-white/10 hover:bg-white/[0.07] hover:border-blue-400/40 transition-all group flex items-start gap-3 backdrop-blur-md"
              >
                <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white/[0.05] border border-white/10 text-gray-300 group-hover:text-blue-400 group-hover:border-blue-400/30 transition-colors">
                  <Icon className="w-4 h-4" />
                </div>
                <div className="flex flex-col gap-0.5 min-w-0">
                  <span className="text-sm font-semibold text-gray-100 group-hover:text-white transition-colors">
                    {s.title}
                  </span>
                  <span className="text-xs text-gray-400">{s.desc}</span>
                </div>
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <div 
      ref={scrollContainerRef}
      onScroll={handleScroll}
      className="flex-1 overflow-y-auto w-full custom-scrollbar pt-8 pb-32 relative"
    >
      <div className="max-w-3xl mx-auto px-4 flex flex-col gap-6">
        {hiddenCount > 0 && (
          <button
            type="button"
            onClick={() => setVisibleCount(prev => Math.min(prev + 50, groupedMessages.length))}
            className="mx-auto px-4 py-1.5 rounded-full text-xs font-medium bg-white/5 hover:bg-white/10 border border-white/10 text-text-secondary hover:text-text-primary transition-colors"
          >
            Load {Math.min(50, hiddenCount)} earlier messages
          </button>
        )}
        {visibleMessages.map((msg) => {
          const isLatestAssistant = msg.role !== "user" && msg.id === lastAssistantId;
          const canRegenerate = isLatestAssistant || msg.status === "cancelled" || msg.status === "failed";
          return (
          <motion.div
            key={msg.id}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.2, ease: "easeOut" }}
            style={{ 
              contentVisibility: "auto", 
              containIntrinsicSize: "0 100px",
            }}
          >
            {msg.role === "user" ? (
              <UserMessage 
                content={msg.content} 
                status={msg.status}
                attachments={msg.attachments}
                isGroupStart={msg.isGroupStart}
                isGroupEnd={msg.isGroupEnd}
                disabled={isGenerating}
                onReply={() => setReplyToMessageId(msg.id)}
                onEdit={(newContent) =>
                  window.dispatchEvent(
                    new CustomEvent("lystra-edit-send", {
                      detail: { messageId: msg.id, content: newContent },
                    })
                  )
                }
              />
            ) : (
              <AssistantMessage 
                content={msg.content} 
                blocks={msg.blocks} 
                status={msg.status}
                isThinking={msg.isThinking} 
                statusText={msg.statusText}
                isLastMessage={isLatestAssistant}
                isGroupStart={msg.isGroupStart}
                isGroupEnd={msg.isGroupEnd}
                onReply={() => setReplyToMessageId(msg.id)}
                onRegenerate={canRegenerate ? () => setRegenerateMessageId(msg.id) : undefined}
                onQuickAdjust={(modifier) => setRegenerateMessageId(msg.id, modifier)}
                onSaveDraft={(updatedText) => handleSaveDraft(msg.id, updatedText)}
              />
            )}
          </motion.div>
          );
        })}
        <div ref={bottomRef} className="h-4 w-full" />
      </div>

      {isAutoScrollPaused && (
        <button
          type="button"
          onClick={jumpToBottom}
          className="fixed bottom-28 left-1/2 -translate-x-1/2 flex items-center gap-2 bg-[#161b22]/90 backdrop-blur-xl border border-white/15 shadow-2xl rounded-full px-4 py-2 text-xs font-medium text-gray-100 hover:text-white hover:bg-[#1f2937] hover:border-blue-400/50 transition-all animate-slideUp z-30"
        >
          <ArrowDown className="w-3.5 h-3.5" />
          {streamingStatus === "streaming" ? "New response · Scroll to bottom" : "Scroll to bottom"}
        </button>
      )}
    </div>
  );
}
