import { ArrowRight, CheckCircle2, FileText, Sparkles } from "lucide-react";
import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { getServerResumesState, getServerSession } from "@/lib/server-auth";

export default async function DashboardPage() {
  const [{ user }, { resumes }] = await Promise.all([getServerSession(), getServerResumesState()]);
  const firstName = user?.full_name.trim().split(/\s+/)[0] || "there";
  const activeResume = resumes.find((r) => r.is_active) ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <Badge variant="accent">Workspace Ready</Badge>
          <h1 className="mt-2 text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px]">
            Welcome back, {firstName}
          </h1>
          <p className="mt-1 text-[16px] text-text-muted">
            {activeResume
              ? "Your active resume is uploaded and text-extracted. Structured AI parsing arrives in M3."
              : "Your GetSwydd account is active. Upload your PDF or DOCX resume to verify text extraction."}
          </p>
        </div>
        <Button asChild className="min-h-[44px] shrink-0">
          <Link href="/onboarding">
            <span>{activeResume ? "Manage resume" : "Upload resume"}</span>
            <ArrowRight className="ml-2 h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
          </Link>
        </Button>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-[18px]">
              {activeResume ? (
                <FileText className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <Sparkles className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
              )}
              <span>{activeResume ? "Active resume ready" : "Next step: Resume upload"}</span>
            </CardTitle>
            <CardDescription>
              {activeResume
                ? `${activeResume.original_filename} (v${activeResume.version_number}) · Extracted via ${activeResume.extraction_method ?? "parser"}`
                : "Upload a PDF or DOCX resume to inspect extracted text before M3 structured skill parsing."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="space-y-2 text-[14px] text-text-muted">
              <li className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-success-text" strokeWidth={1.75} aria-hidden="true" />
                <span>Account created &amp; privacy consent stored</span>
              </li>
              <li className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-success-text" strokeWidth={1.75} aria-hidden="true" />
                <span>
                  {activeResume
                    ? `Active resume extracted (${activeResume.extracted_char_count?.toLocaleString("en-IN") ?? 0} chars)`
                    : `Digest timezone set to ${user?.timezone ?? "Asia/Kolkata"}`}
                </span>
              </li>
            </ul>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-[18px]">Notification status</CardTitle>
            <CardDescription>
              {user?.email_verified
                ? "Your email is verified and ready for alert digests."
                : "Verify your email using the banner above before daily digests can be sent."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Button asChild variant="outline" className="min-h-[44px]">
              <Link href="/settings">Review account settings</Link>
            </Button>
          </CardContent>
        </Card>
      </div>

      <EmptyState
        title="No matched roles yet"
        description="Structured skill extraction ships in M3 and verified job feeds ingest in M4–M5. Ranked matches with deadlines and clear reasons will appear here."
        action={
          <Button asChild variant="outline" className="min-h-[44px]">
            <Link href="/onboarding">{activeResume ? "Preview extracted text" : "Upload your resume"}</Link>
          </Button>
        }
      />
    </div>
  );
}
