import React, { memo } from "react";
import { NovaBlock } from "@/store/chatStore";
import { SourceList, type SourceItemData } from "./SourceList";
import { AgentStatus, ToolExecution } from "./ToolExecution";
import { PlanUI } from "./PlanUI";
import { ApprovalUI } from "./ApprovalUI";
import { MediaBlock } from "./MediaBlock";
import { ImageCarousel, type ImageCarouselItem } from "./ImageCarousel";

interface BlockDataPayload {
  approval_id?: string;
  id?: string;
  fileType?: "image" | "pdf" | "code" | "file";
  url?: string;
  name?: string;
  size?: string;
  action?: string;
  reason?: string;
  status?: string;
  items?: (SourceItemData | ImageCarouselItem)[];
  images?: ImageCarouselItem[];
  text?: string;
  result_summary?: string;
  steps?: { title: string; status: "pending" | "active" | "completed" }[];
}

interface BlocksRendererProps {
  blocks: NovaBlock[];
}

export const BlocksRenderer = memo(function BlocksRenderer({ blocks }: BlocksRendererProps) {
  if (!blocks || blocks.length === 0) return null;

  return (
    <div className="flex flex-col gap-3 mt-2 w-full">
      {blocks.map((block, idx) => {
        // Skip text/markdown blocks as they are handled by the main MarkdownRenderer
        if (block.type === "text" || block.type === "markdown") return null;
        const blockData = ("data" in block ? block.data : block) as BlockDataPayload | undefined;

        switch (block.type) {
          case "image":
          case "file":
            return (
              <MediaBlock
                key={idx}
                type={blockData?.fileType || block.type}
                url={blockData?.url}
                name={blockData?.name}
                size={blockData?.size}
              />
            );
          case "approval":
            return (
              <ApprovalUI
                key={idx}
                approvalId={blockData?.approval_id || blockData?.id}
                action={blockData?.action || "Unknown action"}
                reason={blockData?.reason || "No reason provided"}
                status={(blockData?.status as "pending" | "approved" | "rejected") || "pending"}
              />
            );
          case "images":
            return (
              <ImageCarousel
                key={idx}
                images={(blockData?.items || blockData?.images || []) as ImageCarouselItem[]}
              />
            );
          case "sources":
            return <SourceList key={idx} sources={(blockData?.items || []) as SourceItemData[]} />;
          case "status":
            return <AgentStatus key={idx} status={blockData?.text || ""} />;
          case "tool":
            return (
              <ToolExecution
                key={idx}
                name={blockData?.name || "Tool"}
                status={blockData?.status || "running"}
                result_summary={blockData?.result_summary}
              />
            );
          case "plan":
            return <PlanUI key={idx} steps={blockData?.steps || []} />;
          default:
            return null;
        }
      })}
    </div>
  );
});
