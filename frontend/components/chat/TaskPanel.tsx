import React, { useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { Square, Loader2, Sparkles, X } from "lucide-react";
import { useChatStore } from "@/store/chatStore";

export function TaskPanel() {
  const activeTask = useChatStore((state) => state.activeTask);
  const setActiveTask = useChatStore((state) => state.setActiveTask);
  const [isCancelling, setIsCancelling] = useState(false);

  if (!activeTask) return null;

  const handleCancel = () => {
    setIsCancelling(true);
    try {
      window.dispatchEvent(new Event("lystra-stop-stream"));
    } finally {
      setActiveTask(null);
      setIsCancelling(false);
    }
  };

  return (
    <AnimatePresence>
      <motion.div
        initial={{ opacity: 0, y: -20, scale: 0.95 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: -10, scale: 0.95 }}
        transition={{ duration: 0.2 }}
        className="absolute top-16 left-1/2 -translate-x-1/2 z-40 w-full max-w-lg"
      >
        <div className="mx-4 bg-surface/95 backdrop-blur-xl border border-primary/20 rounded-xl shadow-2xl overflow-hidden shadow-primary/5">
          <div className="bg-primary/10 px-4 py-2.5 flex items-center justify-between border-b border-primary/10">
            <div className="flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-primary" aria-hidden="true" />
              <span className="font-semibold text-primary text-xs uppercase tracking-wider">Active Agent Task</span>
            </div>
            <button
              type="button"
              onClick={() => setActiveTask(null)}
              aria-label="Dismiss task panel"
              className="text-text-muted hover:text-text-primary transition-colors"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          
          <div className="p-4 flex flex-col gap-4">
            <div className="flex flex-col gap-1">
              <span className="text-xs text-text-muted font-medium">Goal</span>
              <span className="text-sm text-text-primary leading-tight">{activeTask.goal || "Processing requested task..."}</span>
            </div>

            <div className="flex flex-col gap-1.5">
              <div className="flex justify-between items-center text-xs">
                <span className="text-text-muted font-medium">Progress</span>
                <span className="text-primary font-medium">{Math.round((activeTask.step / (activeTask.totalSteps || 1)) * 100)}%</span>
              </div>
              <div className="h-1.5 w-full bg-black/40 rounded-full overflow-hidden">
                <div 
                  className="h-full bg-primary transition-all duration-500 ease-out" 
                  style={{ width: `${Math.max(5, (activeTask.step / (activeTask.totalSteps || 1)) * 100)}%` }} 
                />
              </div>
            </div>

            <div className="flex items-center justify-between bg-black/20 p-2.5 rounded-lg border border-white/5">
              <div className="flex items-center gap-2.5 min-w-0">
                <Loader2 className="w-4 h-4 text-primary animate-spin shrink-0" aria-hidden="true" />
                <span className="text-xs text-text-primary truncate">{activeTask.currentAction || "Analyzing..."}</span>
              </div>
              
              <div className="flex items-center gap-1 shrink-0 ml-2">
                <button
                  type="button"
                  onClick={handleCancel}
                  disabled={isCancelling}
                  aria-label="Cancel active task"
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 bg-error/10 hover:bg-error/20 rounded-md text-xs font-medium text-error transition-colors disabled:opacity-50"
                  title="Cancel Task"
                >
                  <Square className="w-3 h-3" fill="currentColor" aria-hidden="true" />
                  <span>Stop</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </motion.div>
    </AnimatePresence>
  );
}
