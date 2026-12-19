import { LegalTimelineShell, type LegalTimelineItem } from "../LegalTimelineShell";

const TERMS_ITEMS: LegalTimelineItem[] = [
  {
    code: "CLAUSE_01 //",
    title: "Official feeds & private capture",
    body: (
      <p>
        GetSwydd helps students organize resumes and discover publicly listed internships and jobs
        from official Greenhouse/Lever company career boards and Jobs by Adzuna, plus private
        listings that you paste or capture from an active browser tab (such as Unstop) with the
        Save to GetSwydd extension. We never scrape LinkedIn, Naukri, Internshala, or Unstop APIs.
      </p>
    ),
  },
  {
    code: "CLAUSE_02 //",
    title: "Evidence-grounded tools only",
    body: (
      <p>
        GetSwydd generates optional, evidence-grounded tailored resume sections and cover letters
        strictly from facts you have confirmed in your profile (blocking unsupported claims
        deterministically), and never automatically submits applications or sends email on your
        behalf. All outbound applications happen on the original apply page or your own Gmail
        compose tab with your explicit review.
      </p>
    ),
  },
  {
    code: "CLAUSE_03 //",
    title: "Verify dates & eligibility",
    body: (
      <p>
        Deadlines and fit scores are decision aids only; always verify final eligibility and dates
        directly on the original apply page.
      </p>
    ),
  },
];

export default function TermsPage() {
  return (
    <LegalTimelineShell
      eyebrow="( TERMS OF USE )"
      headingLines={["TERMS &", "POLICY."]}
      subtitle="Clear rules covering official job sources, student-reviewed applications, and honest scoring limits."
      metaLabel="Phase 1 Pre-Release"
      draftNotice="These terms are a pre-release placeholder for owner/development testing only and will be reviewed before public launch."
      backHref="/signup"
      backLabel="Back to sign up"
      items={TERMS_ITEMS}
    />
  );
}
