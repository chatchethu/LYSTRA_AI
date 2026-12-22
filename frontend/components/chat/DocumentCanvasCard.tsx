"use client";

import React, { useEffect, useState } from "react";
import { FileText, Copy, Check, Download, Maximize2, X, Pencil } from "lucide-react";
import { ResponseRenderer } from "./markdown/ResponseRenderer";

interface DocumentCanvasCardProps {
  title: string;
  content: string;
  isStreaming: boolean;
}

export function DocumentCanvasCard({ title, content, isStreaming }: DocumentCanvasCardProps) {
  const [copied, setCopied] = useState(false);
  const [isExpanded, setIsExpanded] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [editedContent, setEditedContent] = useState<string | null>(null);
  const [prevContent, setPrevContent] = useState(content);

  // Sync local editor only when parent content actually changes (e.g., streaming), never reverting edits on Done
  if (prevContent !== content) {
    setPrevContent(content);
    if (!isEditing) {
      setEditedContent(null);
    }
  }

  const currentContent = editedContent ?? content;

  // Close expanded full-screen view on Escape
  useEffect(() => {
    if (!isExpanded) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setIsExpanded(false);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [isExpanded]);

  const activeText = currentContent.trim();
  const wordCount = activeText ? activeText.split(/\s+/).length : 0;

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(activeText);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Ignore clipboard failures in restricted contexts
    }
  };

  const handleDownload = (ext: "txt" | "md" = "txt") => {
    const blob = new Blob([activeText], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const slug = (title || "draft").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
    a.href = url;
    a.download = `${slug || "draft"}.${ext}`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const cardBody = (
    <div
      className={`my-2 overflow-hidden rounded-2xl border border-white/15 bg-[#12161f] shadow-xl ${
        isExpanded ? "flex max-h-[88vh] flex-col" : ""
      }`}
    >
      {/* Document Header Bar */}
      <div className="flex items-center justify-between gap-3 border-b border-white/10 bg-white/[0.04] px-4 py-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-500/15 text-blue-400">
            <FileText size={16} />
          </div>
          <div className="min-w-0">
            <h4 className="truncate text-sm font-semibold text-gray-100">
              {title || "Draft Document"}
            </h4>
            <span className="text-[11px] text-gray-400">
              {isStreaming ? "Writing draft..." : `${wordCount} ${wordCount === 1 ? "word" : "words"}`}
            </span>
          </div>
        </div>

        {/* Action Buttons */}
        <div className="flex shrink-0 items-center gap-1.5">
          {!isStreaming && (
            <button
              type="button"
              onClick={() => setIsEditing((prev) => !prev)}
              title={isEditing ? "Preview draft" : "Edit draft"}
              aria-pressed={isEditing}
              className={`rounded-lg px-2 py-1.5 text-xs font-medium transition flex items-center gap-1.5 ${
                isEditing
                  ? "bg-blue-500/20 text-blue-300 border border-blue-400/40"
                  : "bg-white/5 text-gray-200 hover:bg-white/15"
              }`}
            >
              <Pencil size={13} />
              <span className="hidden sm:inline">{isEditing ? "Done" : "Edit"}</span>
            </button>
          )}

          <button
            type="button"
            onClick={handleCopy}
            className="flex items-center gap-1.5 rounded-lg bg-white/5 px-2.5 py-1.5 text-xs font-medium text-gray-200 transition hover:bg-white/15"
          >
            {copied ? <Check size={14} className="text-emerald-400" /> : <Copy size={14} />}
            <span>{copied ? "Copied" : "Copy"}</span>
          </button>

          <button
            type="button"
            onClick={() => handleDownload("txt")}
            title="Download as .txt"
            aria-label="Download draft as txt"
            className="rounded-lg bg-white/5 p-1.5 text-gray-300 transition hover:bg-white/15 hover:text-white"
          >
            <Download size={14} />
          </button>

          <button
            type="button"
            onClick={() => setIsExpanded((prev) => !prev)}
            title={isExpanded ? "Close full view" : "Expand document"}
            aria-label={isExpanded ? "Close full view" : "Expand document"}
            className="rounded-lg bg-white/5 p-1.5 text-gray-300 transition hover:bg-white/15 hover:text-white"
          >
            {isExpanded ? <X size={14} /> : <Maximize2 size={14} />}
          </button>
        </div>
      </div>

      {/* Document Content Area */}
      <div
        className={`overflow-y-auto px-6 py-5 text-[15px] leading-7 text-gray-100 custom-scrollbar ${
          isExpanded ? "flex-1" : "max-h-[480px]"
        }`}
      >
        {isEditing ? (
          <textarea
            value={currentContent}
            onChange={(e) => setEditedContent(e.target.value)}
            aria-label="Edit draft document"
            className="min-h-[280px] w-full resize-y bg-transparent font-body text-[15px] leading-7 text-gray-100 outline-none custom-scrollbar"
          />
        ) : (
          <ResponseRenderer content={currentContent} isStreaming={isStreaming} />
        )}
      </div>
    </div>
  );

  if (isExpanded) {
    return (
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title || "Draft Document"}
        onClick={(e) => {
          if (e.target === e.currentTarget) setIsExpanded(false);
        }}
        className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 sm:p-6 backdrop-blur-sm"
      >
        <div className="w-full max-w-4xl">{cardBody}</div>
      </div>
    );
  }

  return cardBody;
}
