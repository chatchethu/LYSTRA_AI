import React, { memo, useMemo } from "react";
import { RefreshCcw, Globe, CloudSun, FileText } from "lucide-react";
import { MessageStatus, NovaBlock } from "@/store/chatStore";
import { ResponseRenderer } from "./markdown/ResponseRenderer";
import { BlocksRenderer } from "./blocks/BlocksRenderer";
import { MessageActions } from "./MessageActions";
import { DocumentCanvasCard } from "./DocumentCanvasCard";

interface AssistantMessageProps {
  content: string;
  blocks?: NovaBlock[];
  status: MessageStatus;
  isThinking?: boolean;
  statusText?: string | null;
  isLastMessage?: boolean;
  isGroupStart?: boolean;
  isGroupEnd?: boolean;
  onRegenerate?: () => void;
  onQuickAdjust?: (modifier: string) => void;
  onReply?: () => void;
  onFeedback?: (vote: "up" | "down") => void;
  onSaveDraft?: (updatedContent: string) => void;
}

const TEXT_BLOCK_TYPES = new Set(["text", "markdown"]);

type ContentSegment =
  | { type: "text"; content: string }
  | { type: "canvas"; title: string; content: string };

function parseCanvasSegments(rawText: string, isStreaming: boolean): ContentSegment[] {
  if (!rawText) return [];
  // Unwrap accidental outer markdown fences around <canvas ...>...</canvas>
  let sanitized = rawText.replace(
    /```(?:xml|html|markdown|md)?\s*\n(<canvas\b[\s\S]*?(?:<\/canvas>|$))\s*(?:\n```)?/gi,
    "$1"
  );
  // While streaming, hide an incomplete trailing opening tag like "<canvas ti" until ">" arrives
  if (isStreaming) {
    sanitized = sanitized.replace(/<canvas\b[^>]*$/, (m) => (m.includes(">") ? m : ""));
  }

  const regex = /<canvas\b([^>]*)>([\s\S]*?)(?:<\/canvas>|$)/gi;
  const titleAttrRegex = /\b(?:title|name)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))/i;
  const segments: ContentSegment[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = regex.exec(sanitized)) !== null) {
    if (match.index > lastIndex) {
      const before = sanitized.slice(lastIndex, match.index).trim();
      if (before) segments.push({ type: "text", content: before });
    }
    const attrMatch = titleAttrRegex.exec(match[1] || "");
    const title = (attrMatch?.[1] ?? attrMatch?.[2] ?? attrMatch?.[3] ?? "Document Draft").trim() || "Document Draft";
    const fullMatch = match[0];
    let body = match[2].replace(/^\n+|\n+$/g, "");
    let trailingOutside = "";

    // Safety net: if a completed message omitted </canvas>, pull any closing chat follow-up back outside the card
    if (!isStreaming && !/<\/canvas>\s*$/i.test(fullMatch)) {
      const tailSplit = body.match(/\n+---\n+([\s\S]*(?:let me know|would you like|feel free to ask|what would you like|you['’]ve got this)[\s\S]*)$/i);
      if (tailSplit && tailSplit.index !== undefined && tailSplit.index > 80) {
        trailingOutside = tailSplit[1].trim();
        body = body.slice(0, tailSplit.index).replace(/\n+$/g, "");
      }
    }

    segments.push({
      type: "canvas",
      title,
      content: body,
    });
    if (trailingOutside) {
      segments.push({ type: "text", content: trailingOutside });
    }
    lastIndex = regex.lastIndex;
  }

  if (lastIndex < sanitized.length) {
    const rest = sanitized.slice(lastIndex).trim();
    if (rest) segments.push({ type: "text", content: rest });
  }

  return segments;
}

function replaceCanvasSegmentContent(rawText: string, targetCanvasIdx: number, newBody: string): string {
  const regex = /(<canvas\b[^>]*>)([\s\S]*?)(<\/canvas>|$)/gi;
  let canvasSeen = 0;
  return rawText.replace(regex, (fullMatch, openTag: string, _oldBody: string, closeTag: string) => {
    const isTarget = canvasSeen === targetCanvasIdx;
    canvasSeen += 1;
    if (!isTarget) return fullMatch;
    const endTag = closeTag || "</canvas>";
    return `${openTag}\n${newBody}\n${endTag}`;
  });
}

function useNormalizedMessage(content: string, blocks: NovaBlock[] | undefined) {
  return useMemo(() => {
    const fallbackBlocks = blocks ?? [];
    const trimmed = typeof content === "string" ? content.trim() : "";

    // Only attempt JSON parse if the content is strictly a JSON array of objects.
    // "[{" + "}]" is the canonical shape of a NovaBlock array from the backend.
    // This permanently prevents false-positive parse attempts on:
    //  - Markdown numbered lists:  "[1] First item..."
    //  - LLM error strings:        "[Error: could not prepare response.]"
    //  - Markdown reference links: "[link text](url)"
    //  - Any other plain text beginning with "["
    if (!trimmed.startsWith("[{") || !trimmed.endsWith("}]")) {
      return { displayContent: content, displayBlocks: fallbackBlocks };
    }

    try {
      const parsed = JSON.parse(trimmed);
      if (!Array.isArray(parsed)) {
        return { displayContent: content, displayBlocks: fallbackBlocks };
      }

      const textBlock = parsed.find((b) => TEXT_BLOCK_TYPES.has(b?.type));
      return {
        displayContent: textBlock?.text ?? textBlock?.content ?? textBlock?.data ?? "",
        displayBlocks: parsed as NovaBlock[],
      };
    } catch {
      // Passed the heuristic but still invalid JSON — silently treat as plain markdown.
      return { displayContent: content, displayBlocks: fallbackBlocks };
    }
  }, [content, blocks]);
}

// removed Brain import

export const AssistantMessage = memo(function AssistantMessage({
  content,
  blocks,
  status,
  isThinking,
  statusText,
  isLastMessage = false,
  onRegenerate,
  onQuickAdjust,
  onReply,
  onFeedback,
  onSaveDraft,
}: AssistantMessageProps) {
  const { displayContent, displayBlocks } = useNormalizedMessage(content, blocks);

  const nonTextBlocks = useMemo(
    () => displayBlocks.filter((b) => !TEXT_BLOCK_TYPES.has(b.type)),
    [displayBlocks]
  );

  const isStreaming = status === "streaming" || status === "pending";
  const segments = useMemo(
    () => parseCanvasSegments(displayContent, isStreaming),
    [displayContent, isStreaming]
  );
  const copyText = useMemo(() => {
    if (!displayContent || !/<canvas\b/i.test(displayContent)) return displayContent;
    return displayContent
      .replace(/<canvas\b[^>]*>/gi, "")
      .replace(/<\/canvas>/gi, "")
      .trim();
  }, [displayContent]);

  return (
    <div className="group relative flex w-full py-5">
      <div className="flex-1 flex flex-col gap-3 min-w-0 border-transparent">
        {(isThinking || Boolean(statusText)) && (
          statusText ? (
            <div role="status" aria-live="polite" className="search-status-pill">
              {/weather|forecast|rain/i.test(statusText) ? (
                <CloudSun className="w-3.5 h-3.5 text-sky-400 shrink-0 animate-pulse" aria-hidden="true" />
              ) : /document|reading|pdf|file/i.test(statusText) ? (
                <FileText className="w-3.5 h-3.5 text-violet-400 shrink-0 animate-pulse" aria-hidden="true" />
              ) : /search|web|research|price|shop|rate/i.test(statusText) ? (
                <Globe className="w-3.5 h-3.5 text-blue-400 shrink-0 animate-spin" style={{ animationDuration: "3s" }} aria-hidden="true" />
              ) : (
                <span className="search-spinner" aria-hidden="true" />
              )}
              <span className="search-status-text">{statusText}</span>
            </div>
          ) : (
            <div
              role="status"
              aria-live="polite"
              className="inline-flex items-center gap-2 text-text-secondary text-xs font-medium bg-white/[0.04] border border-white/10 px-3 py-1.5 rounded-full w-fit"
            >
              <span className="w-1.5 h-1.5 rounded-full bg-primary animate-bounce" style={{ animationDelay: "0ms" }} />
              <span className="w-1.5 h-1.5 rounded-full bg-primary animate-bounce" style={{ animationDelay: "150ms" }} />
              <span className="w-1.5 h-1.5 rounded-full bg-primary animate-bounce" style={{ animationDelay: "300ms" }} />
              <span>Thinking...</span>
            </div>
          )
        )}

        {/* Phase RL-18: Canonical Response Renderer with stream-safe Document Canvas cards */}
        {(displayContent || isStreaming) && (
          <div className="min-w-0 w-full relative space-y-3 [&>*:first-child]:mt-0">
            {segments.length === 0 ? (
              <ResponseRenderer content={displayContent} isStreaming={isStreaming && !isThinking} />
            ) : (
              (() => {
                let canvasCounter = 0;
                return segments.map((seg, idx) => {
                  const segStreaming = isStreaming && !isThinking && idx === segments.length - 1;
                  if (seg.type === "canvas") {
                    const currentCanvasIdx = canvasCounter++;
                    return (
                      <DocumentCanvasCard
                        key={`canvas-${idx}`}
                        title={seg.title}
                        content={seg.content}
                        isStreaming={segStreaming}
                        onSaveEdit={
                          onSaveDraft
                            ? (updatedCanvasText) => {
                                const nextRaw = replaceCanvasSegmentContent(
                                  displayContent,
                                  currentCanvasIdx,
                                  updatedCanvasText
                                );
                                onSaveDraft(nextRaw);
                              }
                            : undefined
                        }
                      />
                    );
                  }
                  return (
                    <ResponseRenderer
                      key={`text-${idx}`}
                      content={seg.content}
                      isStreaming={segStreaming}
                    />
                  );
                });
              })()
            )}
          </div>
        )}

        {/* Handles Phase RL-19 Sources, Plans, Tools */}
        {nonTextBlocks.length > 0 && <BlocksRenderer blocks={nonTextBlocks} />}

        {/* Status / Failures */}
        {status === "failed" && (
          <div className="flex flex-col gap-2 mt-1">
            <div
              role="alert"
              className="text-error text-sm font-medium bg-error/10 border border-error/20 px-3 py-2 rounded-lg w-fit flex items-center gap-2"
            >
              <span>Something went wrong.</span>
            </div>
            {onRegenerate && (
              <button
                type="button"
                onClick={onRegenerate}
                className="w-fit text-xs font-semibold px-3 py-1.5 bg-surface border border-border rounded-md hover:bg-white/5 transition-colors text-text-secondary hover:text-text-primary flex items-center gap-1.5"
              >
                Try again
              </button>
            )}
          </div>
        )}

        {status === "cancelled" && (
          <div className="flex items-center gap-2 mt-1">
            <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-text-muted bg-white/[0.04] border border-white/10 px-2.5 py-0.5 rounded-full">
              <span className="w-1.5 h-1.5 rounded-full bg-text-muted/60" aria-hidden="true" />
              Generation stopped
            </span>
            {onRegenerate && (
              <button
                type="button"
                onClick={onRegenerate}
                aria-label="Regenerate response"
                title="Regenerate"
                className="p-1.5 text-text-muted hover:text-text-primary hover:bg-white/5 rounded-md transition-colors"
              >
                <RefreshCcw className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
            )}
          </div>
        )}

        {/* Phase RL-19: Sleek Hover Action Bar */}
        {status === "completed" && !isStreaming && (
          <MessageActions 
            content={copyText} 
            isLastMessage={isLastMessage}
            onRegenerate={onRegenerate}
            onQuickAdjust={onQuickAdjust}
            onReply={onReply}
            onFeedback={onFeedback} 
          />
        )}
      </div>
    </div>
  );
});
