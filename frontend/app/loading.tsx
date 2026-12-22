export default function Loading() {
  return (
    <div
      className="min-h-screen w-full flex flex-col items-center justify-center bg-background text-text-primary gap-4"
      role="status"
      aria-live="polite"
      aria-label="Loading LYSTRA"
    >
      <div className="w-10 h-10 rounded-full border-2 border-primary/25 border-t-primary animate-spin" />
      <p className="text-sm text-text-secondary font-medium tracking-wide">Loading LYSTRA...</p>
    </div>
  );
}
