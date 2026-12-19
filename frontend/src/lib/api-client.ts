import createClient from "openapi-fetch";

import type { components, paths } from "@/types/api";

export type UserPublic = components["schemas"]["UserPublic"];
export type AuthSessionResponse = components["schemas"]["AuthSessionResponse"];
export type ResumePublic = components["schemas"]["ResumePublic"];
export type ResumeDetail = components["schemas"]["ResumeDetail"];
export type ProfilePublic = components["schemas"]["ProfilePublic"];
export type ProfileWorkspaceStatePublic = components["schemas"]["ProfileWorkspaceStatePublic"];
export type ProfileMutationPublic = components["schemas"]["ProfileMutationPublic"];
export type ProfileUpdateRequest = components["schemas"]["ProfileUpdateRequest"];
export type ProfileConfirmRequest = components["schemas"]["ProfileConfirmRequest"];
export type ProfileVersionItem = components["schemas"]["ProfileVersionItem"];
export type ProfileSkillPublic = components["schemas"]["ProfileSkillPublic"];
export type ProfileSkillUpdateInput = components["schemas"]["ProfileSkillUpdateInput"];
export type SkillTaxonomyItem = components["schemas"]["SkillTaxonomyItem"];
export type ResumeProfile = components["schemas"]["ResumeProfile"];
export type SkillCategory = SkillTaxonomyItem["category"];
export type SkillSource = ProfileSkillPublic["source"];
export type InferredSeniority = NonNullable<ResumeProfile["inferred_seniority"]>;
export type PreferencesPublic = components["schemas"]["PreferencesPublic"];
export type PreferencesUpdate = components["schemas"]["PreferencesUpdate"];
export type MatchItemPublic = components["schemas"]["MatchItemPublic"];
export type MatchJobSummaryPublic = components["schemas"]["MatchJobSummaryPublic"];
export type MatchListResponse = components["schemas"]["MatchListResponse"];
export type MatchRefreshAcceptedResponse = components["schemas"]["MatchRefreshAcceptedResponse"];
export type MatchRunPublic = components["schemas"]["MatchRunPublic"];
export type MatchDetailPublic = components["schemas"]["MatchDetailPublic"];
export type SavedJobItemPublic = components["schemas"]["SavedJobItemPublic"];
export type SavedJobsListResponse = components["schemas"]["SavedJobsListResponse"];
export type JobStatusUpdateResponse = components["schemas"]["JobStatusUpdateResponse"];
export type ApplyPriority = MatchItemPublic["priority"];
export type UserJobStatus = MatchItemPublic["user_status"];
export type NotificationPublic = components["schemas"]["NotificationPublic"];
export type NotificationKind = NotificationPublic["kind"];
export type NotificationListResponse = components["schemas"]["NotificationListResponse"];
export type NotificationReadResponse = components["schemas"]["NotificationReadResponse"];
export type NotificationReadAllResponse = components["schemas"]["NotificationReadAllResponse"];
export type CaptureDuplicateMatch = components["schemas"]["CaptureDuplicateMatch"];
export type CapturePreviewRequest = components["schemas"]["CapturePreviewRequest"];
export type CapturePreviewResponse = components["schemas"]["CapturePreviewResponse"];
export type CaptureConfirmRequest = components["schemas"]["CaptureConfirmRequest"];
export type CaptureConfirmResponse = components["schemas"]["CaptureConfirmResponse"];
export type CaptureDeleteResponse = components["schemas"]["CaptureDeleteResponse"];
export type ExtensionTokenPublic = components["schemas"]["ExtensionTokenPublic"];
export type ExtensionTokenCreateRequest = components["schemas"]["ExtensionTokenCreateRequest"];
export type ExtensionTokenCreateResponse = components["schemas"]["ExtensionTokenCreateResponse"];
export type ExtensionTokenListResponse = components["schemas"]["ExtensionTokenListResponse"];
export type ExtensionPairingCreateRequest = components["schemas"]["ExtensionPairingCreateRequest"];
export type ExtensionPairingCreateResponse = components["schemas"]["ExtensionPairingCreateResponse"];
export type ApplicationAnswersPublic = components["schemas"]["ApplicationAnswersPublic"];
export type WorkAuthorization = NonNullable<ApplicationAnswersPublic["work_authorization"]>;
export type CustomAnswerItem = components["schemas"]["CustomAnswerItem"];
export type CustomAnswerInput = components["schemas"]["CustomAnswerInput"];
export type ApplicationAnswersUpdateRequest =
  components["schemas"]["ApplicationAnswersUpdateRequest"];
export type ApplyChecklistItem = components["schemas"]["ApplyChecklistItem"];
export type ApplicationRecordPublic = components["schemas"]["ApplicationRecordPublic"];
export type ApprovalLogPublic = components["schemas"]["ApprovalLogPublic"];
export type ApplyKitResponse = components["schemas"]["ApplyKitResponse"];
export type ApplyKitUpdateRequest = components["schemas"]["ApplyKitUpdateRequest"];
export type MarkAppliedRequest = components["schemas"]["MarkAppliedRequest"];
export type UndoAppliedRequest = components["schemas"]["UndoAppliedRequest"];
export type ApplicationsListItem = components["schemas"]["ApplicationsListItem"];
export type ApplicationsListResponse = components["schemas"]["ApplicationsListResponse"];
export type GmailAttachmentPreview = components["schemas"]["GmailAttachmentPreview"];
export type AvailableResumeAttachmentInfo =
  components["schemas"]["AvailableResumeAttachmentInfo"];
export type DuplicateRecipientNotice = components["schemas"]["DuplicateRecipientNotice"];
export type GmailDraftPrepareRequest = components["schemas"]["GmailDraftPrepareRequest"];
export type GmailDraftApproveRequest = components["schemas"]["GmailDraftApproveRequest"];
export type GmailDraftStateResponse = components["schemas"]["GmailDraftStateResponse"];
export type SearchFilters = components["schemas"]["SearchFilters"];
export type SearchFieldConfidence = components["schemas"]["SearchFieldConfidence"];
export type SearchParseRequest = components["schemas"]["SearchParseRequest"];
export type ParsedQuery = components["schemas"]["ParsedQuery"];
export type SearchExecuteRequest = components["schemas"]["SearchExecuteRequest"];
export type SearchResultItem = components["schemas"]["SearchResultItem"];
export type SearchExecuteResponse = components["schemas"]["SearchExecuteResponse"];
export type SavedSearchCreateRequest = components["schemas"]["SavedSearchCreateRequest"];
export type SavedSearchUpdateRequest = components["schemas"]["SavedSearchUpdateRequest"];
export type SavedSearchPublic = components["schemas"]["SavedSearchPublic"];
export type SavedSearchListResponse = components["schemas"]["SavedSearchListResponse"];
export type TailorGetResponse = components["schemas"]["TailorGetResponse"];
export type TailoredDocumentPublic = components["schemas"]["TailoredDocumentPublic"];
export type VerifiedTailoredLinePublic = components["schemas"]["VerifiedTailoredLinePublic"];
export type BlockedTailoredLinePublic = components["schemas"]["BlockedTailoredLinePublic"];
export type TailoringFactPublic = components["schemas"]["TailoringFactPublic"];
export type StructuredResumePublic = components["schemas"]["StructuredResumePublic"];
export type StructuredSkillGroupPublic = components["schemas"]["StructuredSkillGroupPublic"];
export type StructuredResumeEntryPublic = components["schemas"]["StructuredResumeEntryPublic"];
export type StructuredEducationPublic = components["schemas"]["StructuredEducationPublic"];
export type ApplicationStage = TrackerCardPublic["stage"];
export type TrackerColumnSummary = components["schemas"]["TrackerColumnSummary"];
export type StageHistoryItemPublic = components["schemas"]["StageHistoryItemPublic"];
export type TrackerCardPublic = components["schemas"]["TrackerCardPublic"];
export type TrackerBoardResponse = components["schemas"]["TrackerBoardResponse"];
export type TrackerMoveRequest = components["schemas"]["TrackerMoveRequest"];
export type SourceAnalyticsRow = components["schemas"]["SourceAnalyticsRow"];
export type TrackerAnalyticsResponse = components["schemas"]["TrackerAnalyticsResponse"];
export type InterviewQuestionPublic = components["schemas"]["InterviewQuestionPublic"];
export type InterviewPrepResponse = components["schemas"]["InterviewPrepResponse"];
export type FlagReason = JobFlagCreateRequest["reason"];
export type JobFlagCreateRequest = components["schemas"]["JobFlagCreateRequest"];
export type JobFlagPublic = components["schemas"]["JobFlagPublic"];
export type AdminOverviewResponse = components["schemas"]["AdminOverviewResponse"];
export type AdminSourceCountPublic = components["schemas"]["AdminSourceCountPublic"];
export type AdminPipelineRunPublic = components["schemas"]["AdminPipelineRunPublic"];
export type AdminFlagItemPublic = components["schemas"]["AdminFlagItemPublic"];
export type AdminFlagListResponse = components["schemas"]["AdminFlagListResponse"];
export type AdminFlagResolveRequest = components["schemas"]["AdminFlagResolveRequest"];
export type AdminDirectJobFlagRequest = components["schemas"]["AdminDirectJobFlagRequest"];
export type AdminAuditEventPublic = components["schemas"]["AdminAuditEventPublic"];
export type AdminAuditLogListResponse = components["schemas"]["AdminAuditLogListResponse"];

export interface ApiErrorBody {
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
  };
}

export class ApiClientError extends Error {
  code: string;
  status: number;
  details: unknown;

  constructor(message: string, code: string, status: number, details: unknown = null) {
    super(message);
    this.name = "ApiClientError";
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

export function extractApiError(error: unknown, status = 500): ApiClientError {
  if (error && typeof error === "object" && "error" in error) {
    const body = error as ApiErrorBody;
    return new ApiClientError(
      body.error?.message || "Something went wrong. Please try again.",
      body.error?.code || "API_ERROR",
      status,
      body.error?.details ?? null,
    );
  }
  return new ApiClientError("Something went wrong. Please try again.", "API_ERROR", status);
}

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
let inflightRefresh: Promise<boolean> | null = null;

async function tryRefreshSession(): Promise<boolean> {
  if (!inflightRefresh) {
    inflightRefresh = (async () => {
      try {
        const res = await fetch("/api/v1/auth/refresh", {
          method: "POST",
          credentials: "include",
          headers: { "X-Requested-With": "GetSwydd" },
        });
        return res.ok;
      } catch {
        return false;
      } finally {
        inflightRefresh = null;
      }
    })();
  }
  return inflightRefresh;
}

export const apiClient = createClient<paths>({
  baseUrl: "",
  fetch: async (input: Request) => {
    const headers = new Headers(input.headers);
    if (MUTATING_METHODS.has(input.method.toUpperCase())) {
      headers.set("X-Requested-With", "GetSwydd");
    }

    const req = new Request(input, { headers, credentials: "include" });
    const firstRes = await fetch(req.clone());

    if (
      firstRes.status === 401 &&
      !input.url.includes("/api/v1/auth/login") &&
      !input.url.includes("/api/v1/auth/refresh") &&
      !input.url.includes("/api/v1/auth/signup")
    ) {
      const refreshed = await tryRefreshSession();
      if (refreshed) {
        return fetch(req);
      }
    }
    return firstRes;
  },
});

export async function uploadResumeFile(
  file: File,
): Promise<{ data?: ResumePublic; error?: ApiClientError }> {
  const sendRequest = async () => {
    const formData = new FormData();
    formData.append("file", file);
    return fetch("/api/v1/resumes", {
      method: "POST",
      body: formData,
      credentials: "include",
      headers: { "X-Requested-With": "GetSwydd" },
    });
  };

  let res = await sendRequest();
  if (res.status === 401 && (await tryRefreshSession())) {
    res = await sendRequest();
  }

  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }

  if (!res.ok) {
    return { error: extractApiError(body, res.status) };
  }
  return { data: body as ResumePublic };
}
