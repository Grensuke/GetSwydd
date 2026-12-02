import { OnboardingWorkspace } from "@/components/onboarding-workspace";
import { getServerResumesState } from "@/lib/server-auth";

export default async function OnboardingPage() {
  const { resumes, activeDetail } = await getServerResumesState();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px]">
          Resume upload &amp; text extraction
        </h1>
        <p className="mt-1 text-[16px] text-text-muted">
          Upload your PDF or DOCX resume to verify clean text extraction before structured profile
          parsing begins in M3.
        </p>
      </div>
      <OnboardingWorkspace initialResumes={resumes} initialSelectedDetail={activeDetail} />
    </div>
  );
}
