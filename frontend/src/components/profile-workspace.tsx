"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Eye,
  History,
  Save,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useForm, useWatch, type Resolver } from "react-hook-form";
import { toast } from "sonner";

import { EmptyState } from "@/components/empty-state";
import {
  EvidencePane,
  MobileEvidenceSheet,
  type EvidenceTarget,
} from "@/components/evidence-pane";
import {
  EducationContactSection,
  ExperienceProjectsSection,
  SkillsMatrixSection,
  SummaryRolesSection,
} from "@/components/profile-sections";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { UnsavedChangesDialog } from "@/components/unsaved-changes-dialog";
import { VersionHistoryDialog } from "@/components/version-history-dialog";
import {
  apiClient,
  extractApiError,
  type ProfilePublic,
  type ProfileVersionItem,
  type ProfileWorkspaceStatePublic,
  type ResumeDetail,
  type SkillTaxonomyItem,
} from "@/lib/api-client";
import { formValuesToUpdateRequest, profileToFormValues } from "@/lib/profile-mappers";
import { profileFormSchema, type ProfileFormValues } from "@/lib/schemas/profile";
import { useUnsavedChangesGuard } from "@/lib/use-unsaved-changes";

function defaultEvidenceForProfile(profile: ProfilePublic | null): EvidenceTarget | null {
  const skills = profile?.skills ?? [];
  if (!profile || skills.length === 0) return null;
  const firstWithSpan = skills.find((s) => s.evidence_found) ?? skills[0];
  if (!firstWithSpan) return null;
  return {
    skillName: firstWithSpan.raw_name,
    evidence: firstWithSpan.evidence,
    evidenceStart: firstWithSpan.evidence_start ?? null,
    evidenceEnd: firstWithSpan.evidence_end ?? null,
    evidenceFound: Boolean(firstWithSpan.evidence_found),
    source: firstWithSpan.source,
  };
}

export function ProfileWorkspace({
  initialState,
  initialVersions,
  taxonomy,
  initialResumeDetailsById,
}: {
  initialState: ProfileWorkspaceStatePublic;
  initialVersions: ProfileVersionItem[];
  taxonomy: SkillTaxonomyItem[];
  initialResumeDetailsById: Record<string, ResumeDetail>;
}) {
  const [workspaceState, setWorkspaceState] = useState<ProfileWorkspaceStatePublic>(initialState);
  const [versions, setVersions] = useState<ProfileVersionItem[]>(initialVersions);
  const [resumeDetails] = useState<Record<string, ResumeDetail>>(initialResumeDetailsById);

  const initialViewing = initialState.draft ?? initialState.active ?? null;
  const [viewingMode, setViewingMode] = useState<"draft" | "active">(
    initialState.draft ? "draft" : "active",
  );
  const activeProfile =
    viewingMode === "draft" && workspaceState.draft
      ? workspaceState.draft
      : (workspaceState.active ?? workspaceState.draft);

  const [selectedEvidence, setSelectedEvidence] = useState<EvidenceTarget | null>(() =>
    defaultEvidenceForProfile(initialViewing),
  );
  const [mobileEvidenceOpen, setMobileEvidenceOpen] = useState(false);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [discardDialogOpen, setDiscardDialogOpen] = useState(false);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [savingDraft, setSavingDraft] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const [switchingVersionId, setSwitchingVersionId] = useState<string | null>(null);

  const emptyDefaults: ProfileFormValues = {
    contact: { full_name: "", email: "", phone: "", location: "", links: [] },
    summary: "",
    inferred_seniority: "",
    target_roles_suggested: [],
    education: [],
    experience: [],
    projects: [],
    skills: [],
    certifications: [],
    achievements: [],
    languages_spoken: [],
  };

  const form = useForm<ProfileFormValues>({
    resolver: zodResolver(profileFormSchema) as unknown as Resolver<ProfileFormValues>,
    defaultValues: activeProfile ? profileToFormValues(activeProfile) : emptyDefaults,
  });

  const unsavedGuard = useUnsavedChangesGuard(form.formState.isDirty);
  const skillCount = useWatch({ control: form.control, name: "skills" }).length;

  async function refreshVersionsList() {
    const { data, response } = await apiClient.GET("/api/v1/profile/versions");
    if (response.ok && data) {
      setVersions(data);
    }
  }

  function loadIntoEditor(nextProfile: ProfilePublic, mode: "draft" | "active") {
    setViewingMode(mode);
    form.reset(profileToFormValues(nextProfile));
    setSelectedEvidence(defaultEvidenceForProfile(nextProfile));
  }

  async function persistDraftEdits(values: ProfileFormValues): Promise<ProfilePublic | null> {
    if (!activeProfile) return null;
    setSavingDraft(true);
    setErrorBanner(null);

    const body = formValuesToUpdateRequest(values, activeProfile);
    const { data, error, response } = await apiClient.PUT("/api/v1/profile", { body });
    setSavingDraft(false);

    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      setErrorBanner(parsed.message);
      toast.error(parsed.message);
      return null;
    }

    const updated = data.profile;
    setWarnings(data.warnings ?? []);
    setWorkspaceState((prev) => ({
      active: updated.is_active ? updated : prev.active,
      draft: !updated.confirmed_by_user ? updated : prev.draft,
    }));
    loadIntoEditor(updated, updated.confirmed_by_user ? "active" : "draft");
    await refreshVersionsList();
    return updated;
  }

  async function handleSaveDraftClick() {
    const valid = await form.trigger();
    if (!valid) {
      toast.error("Please fix highlighted field errors before saving.");
      return;
    }
    const updated = await persistDraftEdits(form.getValues());
    if (updated) {
      toast.success(`Draft v${updated.version_number} saved.`);
    }
  }

  async function handleConfirmClick() {
    if (!activeProfile) return;
    let targetProfile = activeProfile;

    if (form.formState.isDirty) {
      const valid = await form.trigger();
      if (!valid) {
        toast.error("Please fix highlighted field errors before confirming.");
        return;
      }
      const saved = await persistDraftEdits(form.getValues());
      if (!saved) return;
      targetProfile = saved;
    }

    setConfirming(true);
    setErrorBanner(null);
    const { data, error, response } = await apiClient.POST("/api/v1/profile/confirm", {
      body: { profile_id: targetProfile.id },
    });
    setConfirming(false);

    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      setErrorBanner(parsed.message);
      toast.error(parsed.message);
      return;
    }

    setWarnings((prev) => Array.from(new Set([...prev, ...(data.warnings ?? [])])));
    setWorkspaceState({ active: data.profile, draft: null });
    loadIntoEditor(data.profile, "active");
    await refreshVersionsList();
    toast.success(`Profile v${data.profile.version_number} is now active for matching.`);
  }

  async function handleDiscardDraft() {
    if (!workspaceState.draft) return;
    setDiscarding(true);
    setErrorBanner(null);
    const draftId = workspaceState.draft.id;
    const { error, response } = await apiClient.DELETE("/api/v1/profile/{profile_id}", {
      params: { path: { profile_id: draftId } },
    });
    setDiscarding(false);
    setDiscardDialogOpen(false);

    if (error || !response.ok) {
      const parsed = extractApiError(error, response.status);
      setErrorBanner(parsed.message);
      toast.error(parsed.message);
      return;
    }

    setWarnings([]);
    const nextState: ProfileWorkspaceStatePublic = { active: workspaceState.active, draft: null };
    setWorkspaceState(nextState);
    if (nextState.active) {
      loadIntoEditor(nextState.active, "active");
    }
    await refreshVersionsList();
    toast.success("Unconfirmed draft discarded.");
  }

  async function handleActivateVersion(version: ProfileVersionItem) {
    setSwitchingVersionId(version.id);
    setErrorBanner(null);
    const { data, error, response } = await apiClient.POST("/api/v1/profile/confirm", {
      body: { profile_id: version.id },
    });
    setSwitchingVersionId(null);

    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      toast.error(parsed.message);
      return;
    }

    const nextDraft =
      workspaceState.draft && workspaceState.draft.id !== data.profile.id
        ? workspaceState.draft
        : null;
    setWorkspaceState({ active: data.profile, draft: nextDraft });
    loadIntoEditor(data.profile, "active");
    await refreshVersionsList();
    setVersionsOpen(false);
    toast.success(`Switched active profile to v${data.profile.version_number}.`);
  }

  if (!activeProfile) {
    return (
      <Card>
        <CardContent className="pt-6">
          <EmptyState
            title="No structured profile yet"
            description="Upload your resume on Onboarding so GetSwydd can extract your skills, education, and project evidence for review."
            action={
              <Link href="/onboarding">
                <Button>Upload your resume</Button>
              </Link>
            }
          />
        </CardContent>
      </Card>
    );
  }

  const linkedResume = resumeDetails[activeProfile.resume_id] ?? null;

  return (
    <div className="space-y-5">
      {/* Status & Draft-vs-Active Switcher Banner */}
      <Card>
        <CardContent className="flex flex-col gap-4 pt-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[13px] font-semibold text-text">
                v{activeProfile.version_number}
              </span>
              {activeProfile.confirmed_by_user && activeProfile.is_active ? (
                <Badge variant="success">
                  <CheckCircle2 className="h-3 w-3" strokeWidth={1.75} />
                  Active · Confirmed
                </Badge>
              ) : (
                <Badge variant="warning">
                  <Clock className="h-3 w-3" strokeWidth={1.75} />
                  Unconfirmed draft
                </Badge>
              )}
              {form.formState.isDirty ? <Badge variant="accent">Unsaved changes</Badge> : null}
            </div>

            {workspaceState.active && workspaceState.draft ? (
              <p className="text-[13px] text-text-muted">
                {viewingMode === "draft"
                  ? `You are reviewing pending draft v${workspaceState.draft.version_number}. Confirming will replace active v${workspaceState.active.version_number} for daily matching.`
                  : `Viewing active v${workspaceState.active.version_number}. Pending draft v${workspaceState.draft.version_number} is awaiting your review.`}{" "}
                <button
                  type="button"
                  onClick={() =>
                    loadIntoEditor(
                      viewingMode === "draft" ? workspaceState.active! : workspaceState.draft!,
                      viewingMode === "draft" ? "active" : "draft",
                    )
                  }
                  className="font-medium text-accent underline underline-offset-4 cursor-pointer"
                >
                  {viewingMode === "draft"
                    ? `View active v${workspaceState.active.version_number}`
                    : `Review draft v${workspaceState.draft.version_number}`}
                </button>
              </p>
            ) : (
              <p className="text-[13px] text-text-muted">
                {activeProfile.confirmed_by_user
                  ? "Any edits saved here create a new draft version until you confirm."
                  : "Review your extracted fields, then confirm to activate matching."}
              </p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setMobileEvidenceOpen(true)}
              className="lg:hidden"
            >
              <Eye className="h-4 w-4" strokeWidth={1.75} />
              Resume evidence
            </Button>

            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setVersionsOpen(true)}
            >
              <History className="h-4 w-4" strokeWidth={1.75} />
              Versions ({versions.length})
            </Button>

            {workspaceState.draft && !activeProfile.confirmed_by_user ? (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => setDiscardDialogOpen(true)}
                className="text-danger-text hover:bg-danger-soft"
              >
                <Trash2 className="h-4 w-4" strokeWidth={1.75} />
                Discard draft
              </Button>
            ) : null}

            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={savingDraft || confirming || discarding}
              onClick={handleSaveDraftClick}
            >
              <Save className="h-4 w-4" strokeWidth={1.75} />
              {savingDraft ? "Saving..." : "Save draft"}
            </Button>

            <Button
              type="button"
              size="sm"
              disabled={savingDraft || confirming || discarding}
              onClick={handleConfirmClick}
            >
              <CheckCircle2 className="h-4 w-4" strokeWidth={1.75} />
              {confirming
                ? "Confirming..."
                : activeProfile.confirmed_by_user && !form.formState.isDirty
                  ? "Re-confirm active"
                  : "Confirm & activate"}
            </Button>
          </div>
        </CardContent>
      </Card>

      {errorBanner ? (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-[10px] border border-danger/30 bg-danger-soft px-4 py-3 text-[14px] text-danger-text"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-danger" strokeWidth={1.75} />
          <span>{errorBanner}</span>
        </div>
      ) : null}

      {warnings.length > 0 ? (
        <div
          role="status"
          data-testid="sanitizer-warnings-banner"
          className="rounded-[10px] border border-warning/30 bg-warning-soft px-4 py-3 text-[13px] text-warning-text"
        >
          <p className="flex items-center gap-1.5 font-medium">
            <AlertTriangle className="h-4 w-4 shrink-0 text-warning" strokeWidth={1.75} />
            Some submitted details were cleaned up during validation:
          </p>
          <ul className="mt-1.5 list-disc space-y-0.5 pl-5">
            {warnings.map((w, idx) => (
              <li key={idx}>{w}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {/* Two-Pane Desktop Split (Editor left, Sticky EvidencePane right) */}
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1.35fr)_minmax(340px,0.9fr)] lg:items-start">
        <Card>
          <CardContent className="pt-5">
            <form onSubmit={(e) => e.preventDefault()} className="space-y-4">
              <Tabs defaultValue="skills">
                <TabsList className="w-full justify-start overflow-x-auto">
                  <TabsTrigger value="skills" className="shrink-0 whitespace-nowrap">
                    Skills ({skillCount})
                  </TabsTrigger>
                  <TabsTrigger value="summary" className="shrink-0 whitespace-nowrap">
                    Summary &amp; Roles
                  </TabsTrigger>
                  <TabsTrigger value="experience" className="shrink-0 whitespace-nowrap">
                    Experience &amp; Projects
                  </TabsTrigger>
                  <TabsTrigger value="education" className="shrink-0 whitespace-nowrap">
                    Education &amp; Contact
                  </TabsTrigger>
                </TabsList>

                <TabsContent value="skills" className="pt-2">
                  <SkillsMatrixSection
                    form={form}
                    taxonomy={taxonomy}
                    activeSkillName={selectedEvidence?.skillName ?? null}
                    onSelectEvidence={(target, openSheet) => {
                      setSelectedEvidence(target);
                      if (openSheet) {
                        setMobileEvidenceOpen(true);
                      }
                    }}
                  />
                </TabsContent>

                <TabsContent value="summary" className="pt-2">
                  <SummaryRolesSection form={form} />
                </TabsContent>

                <TabsContent value="experience" className="pt-2">
                  <ExperienceProjectsSection form={form} />
                </TabsContent>

                <TabsContent value="education" className="pt-2">
                  <EducationContactSection form={form} />
                </TabsContent>
              </Tabs>
            </form>
          </CardContent>
        </Card>

        <div className="hidden lg:sticky lg:top-6 lg:block">
          <EvidencePane
            extractedText={linkedResume?.extracted_text}
            resumeFilename={linkedResume?.original_filename}
            target={selectedEvidence}
          />
        </div>
      </div>

      {/* Mobile Bottom Sheet for Evidence */}
      <MobileEvidenceSheet
        open={mobileEvidenceOpen}
        onOpenChange={setMobileEvidenceOpen}
        extractedText={linkedResume?.extracted_text}
        resumeFilename={linkedResume?.original_filename}
        target={selectedEvidence}
      />

      {/* Version History Modal */}
      <VersionHistoryDialog
        open={versionsOpen}
        onOpenChange={setVersionsOpen}
        versions={versions}
        selectedProfileId={activeProfile.id}
        busyProfileId={switchingVersionId}
        onActivateVersion={handleActivateVersion}
      />

      {/* Discard Draft Confirmation */}
      <Dialog open={discardDialogOpen} onOpenChange={setDiscardDialogOpen}>
        <DialogContent>
          <DialogTitle>Discard unconfirmed draft?</DialogTitle>
          <DialogDescription>
            Draft v{workspaceState.draft?.version_number} will be permanently deleted.{" "}
            {workspaceState.active
              ? `Your active confirmed profile v${workspaceState.active.version_number} remains active.`
              : "Your uploaded resume file will remain available for re-parsing."}
          </DialogDescription>
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={discarding}
              onClick={() => setDiscardDialogOpen(false)}
            >
              Keep draft
            </Button>
            <Button
              type="button"
              variant="danger"
              disabled={discarding}
              onClick={handleDiscardDraft}
            >
              {discarding ? "Discarding..." : "Discard draft"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Unsaved-Changes Navigation Guard */}
      <UnsavedChangesDialog
        open={unsavedGuard.dialogOpen}
        onStay={unsavedGuard.cancelLeave}
        onDiscardAndLeave={unsavedGuard.confirmLeave}
      />
    </div>
  );
}
