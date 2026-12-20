import { getTranslations } from "next-intl/server";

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

export default async function TermsPage() {
  const t = await getTranslations("legal");
  return (
    <LegalTimelineShell
      eyebrow={t("termsEyebrow")}
      headingLines={[t("termsHeading1"), t("termsHeading2")]}
      subtitle={t("termsSubtitle")}
      metaLabel={t("termsMeta")}
      draftNotice={t("termsDraftNotice")}
      summaryBody={t("termsSummaryBody")}
      backHref="/signup"
      backLabel={t("backToSignup")}
      items={TERMS_ITEMS}
    />
  );
}
