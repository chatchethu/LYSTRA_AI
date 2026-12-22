import Link from "next/link";

export const metadata = {
  title: "Privacy Policy - LYSTRA AI",
  description: "How LYSTRA AI processes, stores, and protects your data.",
};

export default function PrivacyPolicyPage() {
  return (
    <main className="min-h-screen bg-background text-text-primary px-6 py-12">
      <div className="max-w-3xl mx-auto space-y-8">
        <div className="flex items-center justify-between border-b border-border pb-6">
          <div>
            <h1 className="text-3xl font-bold tracking-tight">Privacy Policy</h1>
            <p className="text-sm text-text-muted mt-1">
              Last updated: December 19, 2026 · Aligned with GDPR &amp; India DPDP Act principles
            </p>
          </div>
          <Link
            href="/chat"
            className="px-4 py-2 rounded-lg bg-white/5 border border-border hover:bg-white/10 text-sm font-medium transition-colors"
          >
            Back to Chat
          </Link>
        </div>

        <section className="space-y-3 text-sm leading-relaxed text-text-secondary">
          <h2 className="text-lg font-semibold text-text-primary">1. Data We Process</h2>
          <p>
            LYSTRA AI stores account credentials (email, username, and securely hashed password), conversation messages,
            user-approved memories, and files you explicitly upload so the assistant can provide contextual responses.
          </p>
        </section>

        <section className="space-y-3 text-sm leading-relaxed text-text-secondary">
          <h2 className="text-lg font-semibold text-text-primary">2. Local Model Inference &amp; Storage</h2>
          <p>
            Chat inference and embeddings run locally through your configured Ollama service and are stored in your
            self-hosted PostgreSQL (with pgvector) and Redis instances. Prompts are checked by input safety moderation
            before generation.
          </p>
        </section>

        <section className="space-y-3 text-sm leading-relaxed text-text-secondary">
          <h2 className="text-lg font-semibold text-text-primary">3. Personalization &amp; Consent Disclosure</h2>
          <p>
            By saving your profile preferences (such as Role/Expertise Level, Preferred Response Length, Tone, and
            Custom Instructions), you consent to LYSTRA AI storing these preferences solely to tailor and personalize
            your AI responses. Your preferences and recent conversation history are never used for advertising or shared
            with third-party brokers.
          </p>
        </section>

        <section className="space-y-3 text-sm leading-relaxed text-text-secondary">
          <h2 className="text-lg font-semibold text-text-primary">4. Your Rights (Access, Export &amp; Erasure)</h2>
          <ul className="list-disc pl-5 space-y-1.5">
            <li><strong>Right to Access &amp; Portability:</strong> Export your account data via the privacy export endpoint or Settings.</li>
            <li><strong>Clear Preferences &amp; Delete History:</strong> Use the <em>Clear Preferences</em> and <em>Delete Chat History</em> controls in Settings or Custom Instructions at any time to immediately erase stored preferences or conversations.</li>
            <li><strong>Purpose Limitation:</strong> Your data is used strictly to deliver your assistant experience and is never sold or scraped.</li>
          </ul>
        </section>
      </div>
    </main>
  );
}
