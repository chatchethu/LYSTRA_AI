import React, { memo, useState } from "react";
import clsx from "clsx";
import { MessageAttachment, MessageStatus } from "@/store/chatStore";
import { FileText, FileSpreadsheet, FileCode, Image as ImageIcon, ExternalLink, Pencil, Check, X } from "lucide-react";
import { getSafeUrl } from "@/lib/utils/url";

interface UserMessageProps {
  content: string;
  status: MessageStatus;
  attachments?: MessageAttachment[];
  isGroupStart?: boolean;
  isGroupEnd?: boolean;
  disabled?: boolean;
  onReply?: () => void;
  onEdit?: (newContent: string) => void;
}

function getFileIcon(filename: string, fileType: string) {
  const lower = (filename || "").toLowerCase();
  const type = (fileType || "").toLowerCase();
  if (type === "image" || /\.(jpg|jpeg|png|gif|webp)$/.test(lower)) {
    return <ImageIcon size={20} />;
  }
  if (/\.(csv|xls|xlsx)$/.test(lower)) {
    return <FileSpreadsheet size={20} />;
  }
  if (/\.(py|js|ts|json|html|htm|xml|yaml|yml|md)$/.test(lower)) {
    return <FileCode size={20} />;
  }
  return <FileText size={20} />;
}

function getFileExtLabel(filename: string, fileType: string): string {
  const match = (filename || "").match(/\.([a-z0-9]+)$/i);
  if (match) return match[1].toUpperCase();
  return (fileType || "FILE").toUpperCase();
}

export const UserMessage = memo(function UserMessage({ content, status, attachments = [], disabled = false, onEdit }: UserMessageProps) {
  const [isEditing, setIsEditing] = useState(false);
  const [draft, setDraft] = useState(content);
  const hasText = Boolean(content && content.trim().length > 0);
  const validAttachments = attachments.filter((att) => att && att.file_id && att.filename);

  const commitEdit = () => {
    if (disabled) return;
    const trimmed = draft.trim();
    if (trimmed && trimmed !== content.trim() && onEdit) {
      onEdit(trimmed);
    }
    setIsEditing(false);
  };

  return (
    <div className="group w-full flex justify-end">
      <div
        className={clsx(
          "user-message-container max-w-[75%] transition-opacity duration-300",
          status === "pending" ? "opacity-70" : "opacity-100"
        )}
      >
        {validAttachments.length > 0 && (
          <div className="user-attachments-grid">
            {validAttachments.map((file) => {
              const safeFileUrl = getSafeUrl(file.file_url);
              const cardInner = (
                <>
                  <div className="file-icon-box">
                    {getFileIcon(file.filename, file.file_type)}
                  </div>
                  <div className="file-meta">
                    <span className="file-name">{file.filename}</span>
                    <span className="file-ext">
                      {getFileExtLabel(file.filename, file.file_type)}{safeFileUrl ? " • Click to open" : ""}
                    </span>
                  </div>
                  {safeFileUrl && <ExternalLink size={14} className="file-open-icon" />}
                </>
              );
              return safeFileUrl ? (
                <a
                  key={file.file_id}
                  href={safeFileUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="user-file-card"
                  title={`Open ${file.filename}`}
                >
                  {cardInner}
                </a>
              ) : (
                <div key={file.file_id} className="user-file-card" title={file.filename}>
                  {cardInner}
                </div>
              );
            })}
          </div>
        )}

        {isEditing ? (
          <div className="w-full min-w-[260px] sm:min-w-[380px] rounded-2xl border border-white/15 bg-[#1f2937] p-3 shadow-lg">
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  commitEdit();
                } else if (e.key === "Escape") {
                  setDraft(content);
                  setIsEditing(false);
                }
              }}
              rows={Math.min(8, Math.max(2, draft.split("\n").length))}
              autoFocus
              aria-label="Edit message"
              className="w-full resize-none bg-transparent text-[15px] text-gray-100 outline-none custom-scrollbar"
            />
            <div className="mt-2 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setDraft(content);
                  setIsEditing(false);
                }}
                className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs text-gray-300 hover:bg-white/10 transition"
              >
                <X size={13} />
                Cancel
              </button>
              <button
                type="button"
                onClick={commitEdit}
                disabled={disabled || !draft.trim()}
                className="inline-flex items-center gap-1 rounded-lg bg-primary px-3 py-1 text-xs font-medium text-white hover:bg-primary/90 disabled:opacity-50 transition"
              >
                <Check size={13} />
                Save &amp; Submit
              </button>
            </div>
          </div>
        ) : (
          hasText && (
            <div className="flex items-center gap-2 self-end">
              {onEdit && !disabled && (
                <button
                  type="button"
                  onClick={() => {
                    setDraft(content);
                    setIsEditing(true);
                  }}
                  aria-label="Edit message"
                  title="Edit prompt"
                  className="opacity-0 group-hover:opacity-100 focus:opacity-100 p-1.5 rounded-lg text-gray-400 hover:text-white hover:bg-white/10 transition-all"
                >
                  <Pencil size={13} />
                </button>
              )}
              <div className="px-4 py-2.5 rounded-2xl rounded-tr-sm bg-[#1f2937]/90 border border-white/10 text-gray-100 shadow-sm whitespace-pre-wrap font-body text-[15px] leading-relaxed">
                {content}
              </div>
            </div>
          )
        )}
      </div>
    </div>
  );
});
