"use client";

import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { ExternalLink, X } from "lucide-react";
import { getSafeUrl } from "@/lib/utils/url";

export interface ImageCarouselItem {
  title: string;
  imageUrl: string;
  sourceUrl?: string;
  source?: string;
}

interface ImageCarouselProps {
  images: ImageCarouselItem[];
}

export function ImageCarousel({ images }: ImageCarouselProps) {
  const [hiddenUrls, setHiddenUrls] = useState<Record<string, boolean>>({});
  const [previewItem, setPreviewItem] = useState<ImageCarouselItem | null>(null);

  useEffect(() => {
    if (!previewItem) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPreviewItem(null);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [previewItem]);

  if (!images || images.length === 0) return null;

  const visibleImages = images
    .map((img) => {
      const safeImg = getSafeUrl(img.imageUrl);
      if (!safeImg || !safeImg.startsWith("https://")) return null;
      if (hiddenUrls[safeImg]) return null;
      return {
        ...img,
        safeImg,
        safeSource: getSafeUrl(img.sourceUrl) || safeImg,
      };
    })
    .filter((item): item is NonNullable<typeof item> => item !== null);

  if (visibleImages.length === 0) return null;

  return (
    <>
      <div
        role="region"
        aria-label="Related images"
        className="flex gap-3 overflow-x-auto pb-2 my-1 custom-scrollbar"
      >
        {visibleImages.map((img, idx) => (
          <button
            key={`${img.safeImg}-${idx}`}
            type="button"
            onClick={() => setPreviewItem(img)}
            title={img.title || img.source || "Preview image"}
            className="group relative flex-shrink-0 w-52 h-36 rounded-xl overflow-hidden border border-white/10 bg-white/[0.04] text-left shadow-sm hover:border-white/25 hover:shadow-md transition"
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={img.safeImg}
              alt={img.title || img.source || "Visual result"}
              loading="lazy"
              referrerPolicy="no-referrer"
              onError={() =>
                setHiddenUrls((prev) => ({ ...prev, [img.safeImg]: true }))
              }
              className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
            />
            <div className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/45 to-transparent p-2">
              {img.title && (
                <p className="text-[11px] font-medium text-white line-clamp-1">
                  {img.title}
                </p>
              )}
              {img.source && (
                <span className="text-[10px] text-gray-300 line-clamp-1">
                  {img.source}
                </span>
              )}
            </div>
          </button>
        ))}
      </div>

      {previewItem &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-label={previewItem.title || "Image preview"}
            onClick={(e) => {
              if (e.target === e.currentTarget) setPreviewItem(null);
            }}
            className="fixed inset-0 z-[100] flex items-center justify-center bg-black/85 p-4 sm:p-6 backdrop-blur-sm"
          >
            <div className="relative max-w-4xl w-full rounded-2xl border border-white/15 bg-[#12161f] overflow-hidden shadow-2xl">
              <div className="flex items-center justify-between gap-3 border-b border-white/10 bg-white/[0.04] px-4 py-3">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-gray-100">
                    {previewItem.title || previewItem.source || "Image Preview"}
                  </p>
                  {previewItem.source && (
                    <span className="text-xs text-gray-400">{previewItem.source}</span>
                  )}
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <a
                    href={getSafeUrl(previewItem.sourceUrl) || getSafeUrl(previewItem.imageUrl) || "#"}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-lg bg-white/5 px-2.5 py-1.5 text-xs font-medium text-gray-200 hover:bg-white/15 transition"
                  >
                    <ExternalLink size={13} />
                    <span>Open source</span>
                  </a>
                  <button
                    type="button"
                    onClick={() => setPreviewItem(null)}
                    aria-label="Close image preview"
                    className="rounded-lg bg-white/5 p-1.5 text-gray-300 hover:bg-white/15 hover:text-white transition"
                  >
                    <X size={15} />
                  </button>
                </div>
              </div>
              <div className="flex items-center justify-center bg-black/60 p-4 max-h-[78vh]">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={previewItem.imageUrl}
                  alt={previewItem.title || "Preview"}
                  referrerPolicy="no-referrer"
                  className="max-h-[70vh] max-w-full rounded-lg object-contain"
                />
              </div>
            </div>
          </div>,
          document.body
        )}
    </>
  );
}
