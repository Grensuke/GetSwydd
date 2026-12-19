import { LegalTimelineShell, type LegalTimelineItem } from "../LegalTimelineShell";

const PRIVACY_ITEMS: LegalTimelineItem[] = [
  {
    code: "SECTION_01 //",
    title: "What we extract and why",
    body: (
      <p>
        GetSwydd extracts your education, projects, experience, and skills from uploaded PDF or
        DOCX resumes to match and rank relevant internships and entry-level roles. Contact details
        are excluded from job-ranking prompts.
      </p>
    ),
  },
  {
    code: "SECTION_02 //",
    title: "Forbidden fields",
    body: (
      <p>
        We drop and never store date of birth, age, gender, religion, caste, marital status,
        nationality, photo, parents&apos; details, or any government ID number.
      </p>
    ),
  },
  {
    code: "SECTION_03 //",
    title: "AI processors & encryption",
    body: (
      <p>
        Resume parsing, match explanation, role-grounded tailoring (with contact details omitted
        from prompts), and pasted-posting extraction use <strong>Groq</strong> as our primary LLM
        processor with <strong>Zero Data Retention (ZDR)</strong> enabled (no customer model
        training, no prompt retention). Semantic matching vectors are computed{" "}
        <strong>locally on GetSwydd&apos;s CPU</strong> using an open-source ONNX model (
        <code>BAAI/bge-small-en-v1.5</code>, 384 dims) with zero third-party calls.{" "}
        <strong>Google Gemini</strong> remains strictly blocked for real user data while running on
        the free tier (scanned PDFs require a text-selectable PDF or DOCX). Optional Apply Kit
        sensitive fields (phone number, mailing address, and reusable custom Q&amp;A templates) are
        encrypted at rest with AES-256-GCM bound to your account, never sent to any AI or embedding
        model, and covered by keyed HMAC approval logs when you confirm &ldquo;Mark as
        applied&rdquo;.
      </p>
    ),
  },
  {
    code: "SECTION_04 //",
    title: "Extension, Gmail & capacity",
    body: (
      <p>
        Our optional Chrome extension requests only <code>activeTab</code>, <code>scripting</code>,
        and <code>storage</code> permissions (zero host permissions) and runs strictly when clicked.
        On Greenhouse, Lever, and Unstop application forms, optional AI field suggestions send only
        sanitized form field labels and allowlisted answer key names &mdash; never your decrypted
        name, email, phone, mailing address, custom Q&amp;A text, or resume text &mdash; and the
        extension never clicks Submit. Email drafts build deterministic plain-text messages with{" "}
        <strong>Open in Gmail</strong> (<code>ENABLE_GMAIL_SEND=false</code>; no Google OAuth tokens
        stored, resume attachment opt-in and off by default). Under our current free-tier Groq quota
        (200K tokens/day with ZDR enabled), active LLM usage supports roughly 7&ndash;8 active
        students per day.
      </p>
    ),
  },
  {
    code: "SECTION_05 //",
    title: "Retention, export & deletion",
    body: (
      <p>
        Unconfirmed inactive resumes expire after 30 days, and unsaved matches or read notifications
        expire after 90 days. Confirmed profiles remain until you delete your account. You can
        download a full JSON export or permanently delete your account (with password
        re-authentication) anytime from Settings, or turn off emails via the one-click unsubscribe
        link in any notification email.
      </p>
    ),
  },
];

export default function PrivacyPage() {
  return (
    <LegalTimelineShell
      eyebrow="( PRIVACY NOTICE )"
      headingLines={["PRIVACY", "& DATA."]}
      subtitle="Plain-language disclosure of what GetSwydd extracts, who processes it, and how you control deletion."
      metaLabel="Consent Version: 2026-12-15-v3"
      draftNotice="This notice describes pre-release data handling for owner/development testing only; no claims of formal legal compliance are made."
      backHref="/signup"
      backLabel="Back to sign up"
      items={PRIVACY_ITEMS}
    />
  );
}
