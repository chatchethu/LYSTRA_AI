import React, { memo, useState, useCallback, useEffect, useRef } from "react";
import { Check, Copy, MessageSquareReply, RefreshCcw, SlidersHorizontal, ThumbsUp, ThumbsDown } from "lucide-react";

interface MessageActionsProps {
  content: string;
  isLastMessage?: boolean;
  onRegenerate?: () => void;
  onQuickAdjust?: (modifier: string) => void;
  onReply?: () => void;
  onFeedback?: (vote: "up" | "down") => void;
}

const QUICK_ADJUST_OPTIONS = [
  { label: "Shorter", modifier: "Make this response significantly shorter and more concise (TL;DR)." },
  { label: "More Formal", modifier: "Rewrite this response in a more formal, executive tone." },
  { label: "Explain Simply", modifier: "Explain this simply in plain language without technical jargon." },
  { label: "Polish English", modifier: "Rewrite this for natural, polished, fluent English flow." },
];

export const MessageActions = memo(function MessageActions({ content, isLastMessage = false, onRegenerate, onQuickAdjust, onReply, onFeedback }: MessageActionsProps) {
  const [vote, setVote] = useState<"up" | "down" | null>(null);
  const [copied, setCopied] = useState(false);
  const [toneMenuOpen, setToneMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Ignore clipboard failures in restricted contexts
    }
  }, [content]);

  const handleVote = useCallback(
    (next: "up" | "down") => {
      setVote((prev) => (prev === next ? null : next));
      onFeedback?.(next);
    },
    [onFeedback]
  );

  useEffect(() => {
    if (!toneMenuOpen) return;
    const handleOutside = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setToneMenuOpen(false);
      }
    };
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === "Escape") setToneMenuOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [toneMenuOpen]);

  return (
    <div
      className={`mt-1 flex items-center gap-1 -ml-1.5 transition-opacity duration-150 ${
        isLastMessage ? "opacity-100" : "opacity-0 group-hover:opacity-100 focus-within:opacity-100"
      }`}
    >
      <button
        type="button"
        onClick={handleCopy}
        aria-label={copied ? "Copied" : "Copy response"}
        title={copied ? "Copied" : "Copy"}
        className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs text-text-muted transition hover:bg-white/10 hover:text-text-primary"
      >
        {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" aria-hidden="true" /> : <Copy className="w-3.5 h-3.5" aria-hidden="true" />}
        <span>{copied ? "Copied" : "Copy"}</span>
      </button>
      {onRegenerate && (
        <button
          type="button"
          onClick={onRegenerate}
          aria-label="Regenerate response"
          className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs text-text-muted transition hover:bg-white/10 hover:text-text-primary"
          title="Regenerate"
        >
          <RefreshCcw className="w-3.5 h-3.5" aria-hidden="true" />
          <span className="hidden sm:inline">Regenerate</span>
        </button>
      )}
      {onQuickAdjust && (
        <div ref={menuRef} className="relative">
          <button
            type="button"
            onClick={() => setToneMenuOpen((prev) => !prev)}
            aria-expanded={toneMenuOpen}
            aria-haspopup="menu"
            title="Adjust tone"
            className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs text-text-muted transition hover:bg-white/10 hover:text-text-primary"
          >
            <SlidersHorizontal className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Adjust</span>
          </button>

          {toneMenuOpen && (
            <div
              role="menu"
              className="absolute left-0 bottom-full mb-2 z-30 w-44 rounded-xl border border-white/10 bg-[#161b22]/90 backdrop-blur-xl p-1 shadow-2xl"
            >
              {QUICK_ADJUST_OPTIONS.map((opt) => (
                <button
                  key={opt.label}
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setToneMenuOpen(false);
                    onQuickAdjust(opt.modifier);
                  }}
                  className="w-full rounded-lg px-3 py-1.5 text-left text-xs text-gray-200 transition hover:bg-white/10 hover:text-white"
                >
                  {opt.label}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
      {onReply && (
        <button
          type="button"
          onClick={onReply}
          aria-label="Reply to message"
          className="p-1.5 text-text-muted hover:text-text-primary hover:bg-white/10 rounded-lg transition-colors"
          title="Reply"
        >
          <MessageSquareReply className="w-3.5 h-3.5" aria-hidden="true" />
        </button>
      )}
      <div className="w-px h-3 bg-white/10 mx-1" />
      <button
        type="button"
        onClick={() => handleVote("up")}
        aria-pressed={vote === "up"}
        aria-label="Good response"
        className={`p-1.5 rounded-lg transition-colors ${vote === "up" ? "text-success bg-success/10" : "text-text-muted hover:text-success hover:bg-success/10"}`}
        title="Good response"
      >
        <ThumbsUp className="w-3.5 h-3.5" aria-hidden="true" />
      </button>
      <button
        type="button"
        onClick={() => handleVote("down")}
        aria-pressed={vote === "down"}
        aria-label="Bad response"
        className={`p-1.5 rounded-lg transition-colors ${vote === "down" ? "text-error bg-error/10" : "text-text-muted hover:text-error hover:bg-error/10"}`}
        title="Bad response"
      >
        <ThumbsDown className="w-3.5 h-3.5" aria-hidden="true" />
      </button>
    </div>
  );
});
