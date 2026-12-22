import React, { memo } from "react";
import { Link2 } from "lucide-react";
import { getSafeUrl } from "@/lib/utils/url";

export interface SourceItemData {
  title: string;
  url?: string;
  domain?: string;
  snippet?: string;
}

export const SourceItem = memo(function SourceItem({ src }: { src: SourceItemData }) {
  let domain = src.domain || "Source";
  if (!src.domain && src.url) {
    try {
      domain = new URL(src.url).hostname.replace(/^www\./, "");
    } catch {
      domain = "Source";
    }
  }
  const isRawWeatherApi = Boolean(src.url && /(^|\.)open-meteo\.com(?:\/|$)/i.test(src.url));
  if (isRawWeatherApi) {
    return (
      <span
        title="Open-Meteo Weather Data"
        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/[0.04] border border-white/10 text-xs font-medium text-text-muted max-w-[200px]"
      >
        <Link2 className="w-3 h-3 shrink-0 text-text-muted" />
        <span className="truncate">Open-Meteo Weather Data</span>
      </span>
    );
  }
  const safeUrl = getSafeUrl(src.url);
  if (!safeUrl) {
    return (
      <span
        title={src.title || domain}
        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/[0.04] border border-white/10 text-xs font-medium text-text-muted max-w-[200px]"
      >
        <Link2 className="w-3 h-3 shrink-0 text-text-muted" />
        <span className="truncate">{domain}</span>
      </span>
    );
  }
  return (
    <a
      href={safeUrl}
      target="_blank"
      rel="noreferrer noopener"
      title={src.title || domain}
      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/[0.04] border border-white/10 hover:border-primary/40 hover:bg-white/[0.08] text-xs font-medium text-text-secondary hover:text-text-primary transition-all max-w-[200px]"
    >
      <Link2 className="w-3 h-3 shrink-0 text-text-muted" />
      <span className="truncate">{domain}</span>
    </a>
  );
});

export const SourceList = memo(function SourceList({ sources }: { sources: SourceItemData[] }) {
  if (!sources || sources.length === 0) return null;

  return (
    <div className="flex flex-col gap-2 mt-2 w-full">
      <div className="text-[11px] font-semibold uppercase tracking-widest text-text-muted flex items-center gap-1.5">
        <Link2 className="w-3 h-3" />
        Sources
      </div>
      <div className="flex flex-wrap gap-1.5">
        {sources.map((src, i) => (
          <SourceItem key={src.url || i} src={src} />
        ))}
      </div>
    </div>
  );
});
