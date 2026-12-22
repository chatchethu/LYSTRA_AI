import React, { memo, useState } from "react";
import dynamic from "next/dynamic";
import { Copy, Check } from "lucide-react";

// FE-91: Dynamically import SyntaxHighlighter to avoid blocking the main thread during initial load
const SyntaxHighlighter = dynamic(
  () => import("react-syntax-highlighter").then((mod) => mod.Prism),
  { ssr: false, loading: () => <div className="p-4 text-xs text-gray-400">Loading code block...</div> }
);

import { oneDark } from "react-syntax-highlighter/dist/cjs/styles/prism";

interface CodeBlockProps {
  language: string;
  value: string;
}

export const CodeBlock = memo(function CodeBlock({ language, value }: CodeBlockProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback ignored in non-secure contexts
    }
  };

  return (
    <div className="my-4 overflow-hidden rounded-xl border border-white/10 bg-[#0d1117] shadow-lg shadow-black/20">
      {/* Header Bar */}
      <div className="flex items-center justify-between border-b border-white/10 bg-white/[0.04] px-4 py-2 text-xs text-gray-400">
        <span className="font-mono uppercase tracking-wider">{language || "code"}</span>
        <button
          type="button"
          onClick={handleCopy}
          aria-label={copied ? "Code copied" : "Copy code"}
          className="flex items-center gap-1.5 rounded-md px-2 py-1 text-gray-300 transition hover:bg-white/10 hover:text-white"
        >
          {copied ? <Check size={14} className="text-emerald-400" /> : <Copy size={14} />}
          <span>{copied ? "Copied" : "Copy"}</span>
        </button>
      </div>

      {/* Highlighted Code */}
      <div className="overflow-x-auto custom-scrollbar">
        <SyntaxHighlighter
          language={language || "text"}
          style={oneDark}
          customStyle={{
            margin: 0,
            padding: "16px",
            background: "transparent",
            fontSize: "13.5px",
            lineHeight: "1.6",
          }}
          codeTagProps={{
            style: { fontFamily: "var(--font-roboto-mono), ui-monospace, monospace" },
          }}
        >
          {value}
        </SyntaxHighlighter>
      </div>
    </div>
  );
});
