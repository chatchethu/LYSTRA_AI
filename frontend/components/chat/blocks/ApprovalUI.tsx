import React, { useState } from "react";
import { AlertTriangle, Check, X } from "lucide-react";
import { fetchApi } from "@/lib/api/client";

interface ApprovalUIProps {
  approvalId?: string;
  action: string;
  reason: string;
  onApprove?: () => void;
  onReject?: () => void;
  status?: "pending" | "approved" | "rejected";
}

export function ApprovalUI({
  approvalId,
  action,
  reason,
  onApprove,
  onReject,
  status = "pending",
}: ApprovalUIProps) {
  const [localStatus, setLocalStatus] = useState<"pending" | "approved" | "rejected">(status);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const resolvedStatus = status !== "pending" ? status : localStatus;

  const handleDecision = async (decision: "approved" | "rejected") => {
    setError(null);
    if (decision === "approved" && onApprove) {
      onApprove();
      setLocalStatus("approved");
      return;
    }
    if (decision === "rejected" && onReject) {
      onReject();
      setLocalStatus("rejected");
      return;
    }
    if (!approvalId) {
      setError("Approval request ID is missing.");
      return;
    }
    setIsSubmitting(true);
    try {
      const endpoint =
        decision === "approved"
          ? `/api/v1/tools/approvals/${encodeURIComponent(approvalId)}/approve`
          : `/api/v1/tools/approvals/${encodeURIComponent(approvalId)}/deny`;
      await fetchApi(endpoint, { method: "POST" });
      setLocalStatus(decision);
    } catch (err: unknown) {
      setError(err instanceof Error && err.message ? err.message : "Failed to submit decision.");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="w-full max-w-md bg-surface border border-warning/30 rounded-xl overflow-hidden shadow-sm">
      <div className="bg-warning/10 px-4 py-2.5 flex items-center gap-2 border-b border-warning/20">
        <AlertTriangle className="w-4 h-4 text-warning" aria-hidden="true" />
        <span className="font-semibold text-warning text-sm tracking-wide">LYSTRA needs your approval</span>
      </div>

      <div className="p-4 flex flex-col gap-3">
        <div className="flex flex-col gap-1 text-sm">
          <span className="text-text-muted font-medium text-xs uppercase tracking-wider">Action</span>
          <span className="text-text-primary">{action}</span>
        </div>

        <div className="flex flex-col gap-1 text-sm">
          <span className="text-text-muted font-medium text-xs uppercase tracking-wider">Why</span>
          <span className="text-text-secondary leading-relaxed">{reason}</span>
        </div>

        {error && (
          <p role="alert" className="text-xs text-error bg-error/10 border border-error/20 rounded-lg px-3 py-2">
            {error}
          </p>
        )}

        {resolvedStatus === "pending" ? (
          <div className="flex items-center gap-3 mt-2">
            <button
              type="button"
              disabled={isSubmitting}
              onClick={() => void handleDecision("approved")}
              className="flex-1 bg-primary text-white py-2 rounded-lg text-sm font-semibold flex items-center justify-center gap-2 hover:bg-primary/90 transition-colors disabled:opacity-50"
            >
              <Check className="w-4 h-4" aria-hidden="true" />
              Approve
            </button>
            <button
              type="button"
              disabled={isSubmitting}
              onClick={() => void handleDecision("rejected")}
              className="flex-1 bg-surface border border-border text-text-primary py-2 rounded-lg text-sm font-semibold flex items-center justify-center gap-2 hover:bg-white/5 transition-colors disabled:opacity-50"
            >
              <X className="w-4 h-4" aria-hidden="true" />
              Reject
            </button>
          </div>
        ) : (
          <div
            className={`mt-2 py-2 rounded-lg text-sm font-semibold flex items-center justify-center gap-2 ${
              resolvedStatus === "approved" ? "bg-success/10 text-success" : "bg-error/10 text-error"
            }`}
          >
            {resolvedStatus === "approved" ? (
              <>
                <Check className="w-4 h-4" aria-hidden="true" /> Approved
              </>
            ) : (
              <>
                <X className="w-4 h-4" aria-hidden="true" /> Rejected
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
