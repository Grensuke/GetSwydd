"use client";

import {
  AlertCircle,
  Bell,
  BellOff,
  Bookmark,
  BookmarkCheck,
  ExternalLink,
  Filter,
  Loader2,
  MapPin,
  Play,
  Plus,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { CompanyAvatar } from "@/components/company-avatar";
import { DeadlineBadge } from "@/components/deadline-badge";
import { EmptyState } from "@/components/empty-state";
import { FitRing } from "@/components/fit-ring";
import { SkillChip } from "@/components/skill-chip";
import { SourceAttribution } from "@/components/source-attribution";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  apiClient,
  extractApiError,
  type MatchJobSummaryPublic,
  type ParsedQuery,
  type SavedSearchPublic,
  type SearchExecuteResponse,
  type SearchFilters,
  type SearchResultItem,
  type UserJobStatus,
} from "@/lib/api-client";
import { formatApiError } from "@/lib/i18n/errors";
import { formatLocalizedNumber } from "@/lib/i18n/format";
import { classifyMatchReason } from "@/lib/i18n/match-reasons";
import { SEARCH_STRINGS } from "@/lib/i18n/search-strings";
import {
  formatCompensation,
  formatDeadlineInfo,
  formatLocationLabel,
  formatPriorityMeta,
  getSafeExternalUrl,
} from "@/lib/job-format";
import { cn } from "@/lib/utils";

const EMPTY_FILTERS: SearchFilters = {
  skills: [],
  locations: [],
  opportunity_type: null,
  min_stipend_inr: null,
  remote_only: null,
  keywords: [],
};

export interface SearchWorkspaceProps {
  initialSavedSearches: SavedSearchPublic[];
  maxSavedSearches?: number;
  hasConfirmedProfile?: boolean;
  initialQuery?: string;
}

function toJobSummary(item: SearchResultItem): MatchJobSummaryPublic {
  return {
    id: item.job_id,
    title: item.title,
    company: item.company,
    location: item.location,
    location_raw: item.location_raw,
    is_remote: item.is_remote,
    opportunity_type: item.opportunity_type,
    stipend_min: item.stipend_min,
    stipend_max: item.stipend_max,
    salary_min: item.salary_min,
    salary_max: item.salary_max,
    currency: item.currency,
    compensation_period: item.compensation_period,
    is_estimated: false,
    apply_url: item.apply_url,
    source_attribution: item.source_attribution,
    origin: item.origin,
    source_label: item.source_label,
    visibility: item.visibility,
    deadline: item.deadline,
    deadline_source: item.deadline_source,
    posted_at: item.posted_at,
    is_active: true,
  };
}

function hasAnyFilter(filters: SearchFilters): boolean {
  return Boolean(
    filters.skills?.length ||
      filters.locations?.length ||
      filters.keywords?.length ||
      filters.opportunity_type ||
      filters.min_stipend_inr !== null ||
      filters.remote_only !== null,
  );
}

export function SearchWorkspace({
  initialSavedSearches,
  maxSavedSearches = 10,
  hasConfirmedProfile = true,
  initialQuery = "",
}: SearchWorkspaceProps) {
  const t = useTranslations("search");
  const tMatches = useTranslations("matches");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const [queryText, setQueryText] = useState(initialQuery);
  const autoRanInitialRef = useRef(false);
  const [filters, setFilters] = useState<SearchFilters>(EMPTY_FILTERS);
  const [parsedMeta, setParsedMeta] = useState<ParsedQuery | null>(null);
  const [results, setResults] = useState<SearchExecuteResponse | null>(null);

  const [isSearching, setIsSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  const [cityDraft, setCityDraft] = useState("");
  const [skillDraft, setSkillDraft] = useState("");
  const [stipendDraft, setStipendDraft] = useState("");

  const [savedSearches, setSavedSearches] = useState<SavedSearchPublic[]>(initialSavedSearches);
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveNameDraft, setSaveNameDraft] = useState("");
  const [isSavingSearch, setIsSavingSearch] = useState(false);
  const [busySavedId, setBusySavedId] = useState<string | null>(null);
  const [busyJobIds, setBusyJobIds] = useState<Record<string, boolean>>({});

  async function runSearchWithFilters(nextFilters: SearchFilters, rawQuery: string | null) {
    setIsSearching(true);
    setSearchError(null);
    const { data, error, response } = await apiClient.POST("/api/v1/search", {
      body: {
        query_text: rawQuery,
        filters: nextFilters,
        limit: 25,
        offset: 0,
      },
    });
    setIsSearching(false);
    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      setSearchError(tErr(formatApiError(parsed.code, response.status)));
      return;
    }
    setResults(data);
  }

  async function handleParseAndSearch(rawQuery: string) {
    const trimmed = rawQuery.trim();
    if (!trimmed) return;
    setQueryText(trimmed);
    setIsSearching(true);
    setSearchError(null);

    const parseRes = await apiClient.POST("/api/v1/search/parse", {
      body: { query: trimmed },
    });
    if (parseRes.error || !parseRes.response.ok || !parseRes.data) {
      setIsSearching(false);
      const parsed = extractApiError(parseRes.error, parseRes.response.status);
      setSearchError(tErr(formatApiError(parsed.code, parseRes.response.status)));
      return;
    }

    const parsed = parseRes.data;
    setParsedMeta(parsed);
    setFilters(parsed.filters);
    setStipendDraft(
      parsed.filters.min_stipend_inr !== null && parsed.filters.min_stipend_inr !== undefined
        ? String(parsed.filters.min_stipend_inr)
        : "",
    );

    await runSearchWithFilters(parsed.filters, trimmed);
  }

  useEffect(() => {
    const trimmed = initialQuery.trim();
    if (!trimmed || autoRanInitialRef.current) return;
    autoRanInitialRef.current = true;
    void handleParseAndSearch(trimmed);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQuery]);

  function handleFormSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    void handleParseAndSearch(queryText);
  }

  function applyEditedFilters(nextFilters: SearchFilters) {
    setFilters(nextFilters);
    void runSearchWithFilters(nextFilters, queryText.trim() || null);
  }

  function removeSkill(skill: string) {
    applyEditedFilters({
      ...filters,
      skills: (filters.skills ?? []).filter((s) => s !== skill),
    });
  }

  function removeLocation(city: string) {
    applyEditedFilters({
      ...filters,
      locations: (filters.locations ?? []).filter((c) => c !== city),
    });
  }

  function removeKeyword(kw: string) {
    applyEditedFilters({
      ...filters,
      keywords: (filters.keywords ?? []).filter((k) => k !== kw),
    });
  }

  function handleAddLocation() {
    const clean = cityDraft.trim();
    if (!clean) return;
    const existing = filters.locations ?? [];
    if (existing.some((c) => c.toLowerCase() === clean.toLowerCase())) {
      setCityDraft("");
      return;
    }
    setCityDraft("");
    applyEditedFilters({ ...filters, locations: [...existing, clean] });
  }

  function handleAddSkill() {
    const clean = skillDraft.trim();
    if (!clean) return;
    const existing = filters.skills ?? [];
    if (existing.some((s) => s.toLowerCase() === clean.toLowerCase())) {
      setSkillDraft("");
      return;
    }
    setSkillDraft("");
    applyEditedFilters({ ...filters, skills: [...existing, clean] });
  }

  function handleApplyStipend() {
    const digits = stipendDraft.replace(/[^\d]/g, "");
    if (!digits) {
      applyEditedFilters({ ...filters, min_stipend_inr: null });
      return;
    }
    const parsedNum = Number.parseInt(digits, 10);
    if (!Number.isFinite(parsedNum) || parsedNum <= 0) {
      applyEditedFilters({ ...filters, min_stipend_inr: null });
      return;
    }
    applyEditedFilters({ ...filters, min_stipend_inr: parsedNum });
  }

  async function handleSaveSearch(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const cleanName = saveNameDraft.trim();
    if (!cleanName) return;
    setIsSavingSearch(true);
    const { data, error, response } = await apiClient.POST("/api/v1/saved-searches", {
      body: {
        name: cleanName,
        query_text: queryText.trim() || cleanName,
        filters,
      },
    });
    setIsSavingSearch(false);
    if (error || !response.ok || !data) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }
    setSavedSearches((prev) => [data, ...prev]);
    setSaveNameDraft("");
    setSaveOpen(false);
    toast.success(SEARCH_STRINGS.savedSearchCreatedToast);
  }

  async function handleToggleSavedSearch(item: SavedSearchPublic) {
    setBusySavedId(item.id);
    const { data, error, response } = await apiClient.PATCH("/api/v1/saved-searches/{search_id}", {
      params: { path: { search_id: item.id } },
      body: { is_active: !item.is_active },
    });
    setBusySavedId(null);
    if (error || !response.ok || !data) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }
    setSavedSearches((prev) => prev.map((s) => (s.id === item.id ? data : s)));
    toast.success(
      data.is_active ? SEARCH_STRINGS.savedSearchResumedToast : SEARCH_STRINGS.savedSearchPausedToast,
    );
  }

  async function handleDeleteSavedSearch(searchId: string) {
    setBusySavedId(searchId);
    const { error, response } = await apiClient.DELETE("/api/v1/saved-searches/{search_id}", {
      params: { path: { search_id: searchId } },
    });
    setBusySavedId(null);
    if (error || !response.ok) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }
    setSavedSearches((prev) => prev.filter((s) => s.id !== searchId));
    toast.success(SEARCH_STRINGS.savedSearchDeletedToast);
  }

  function handleRunSavedSearch(item: SavedSearchPublic) {
    setQueryText(item.query_text);
    setParsedMeta(null);
    setFilters(item.filters);
    setStipendDraft(
      item.filters.min_stipend_inr !== null && item.filters.min_stipend_inr !== undefined
        ? String(item.filters.min_stipend_inr)
        : "",
    );
    void runSearchWithFilters(item.filters, item.query_text);
  }

  async function handleJobStatus(jobId: string, nextStatus: UserJobStatus) {
    setBusyJobIds((prev) => ({ ...prev, [jobId]: true }));
    const { data, error, response } = await apiClient.PUT("/api/v1/jobs/{job_id}/status", {
      params: { path: { job_id: jobId } },
      body: { status: nextStatus },
    });
    setBusyJobIds((prev) => ({ ...prev, [jobId]: false }));
    if (error || !response.ok || !data) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }
    setResults((prev) => {
      if (!prev) return prev;
      if (nextStatus === "dismissed") {
        toast.success(t("dismissedToast"));
        return {
          ...prev,
          items: prev.items.filter((x) => x.job_id !== jobId),
          total: Math.max(0, prev.total - 1),
        };
      }
      toast.success(nextStatus === "saved" ? t("savedToast") : t("unsavedToast"));
      return {
        ...prev,
        items: prev.items.map((x) => (x.job_id === jobId ? { ...x, user_status: nextStatus } : x)),
      };
    });
  }

  const exampleQueries = [
    t("example1"),
    t("example2"),
    t("example3"),
    t("example4"),
  ];

  return (
    <div className="w-full space-y-6 pb-4">
      <header className="space-y-1.5">
        <h1 tabIndex={-1} className="font-sans text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px] focus:outline-none">
          {t("pageTitle")}
        </h1>
        <p className="max-w-3xl text-[14px] leading-[1.55] text-text-muted">
          {t("pageSubtitle")}
        </p>
      </header>

      <Card>
        <CardContent className="space-y-4 p-4 sm:p-5">
          <form onSubmit={handleFormSubmit} className="flex flex-col gap-2.5 sm:flex-row">
            <div className="relative min-w-0 flex-1">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-text-muted"
                aria-hidden="true"
              />
              <Input
                value={queryText}
                onChange={(e) => setQueryText(e.target.value)}
                aria-label={t("searchFormLabel")}
                placeholder={t("searchInputPlaceholder")}
                maxLength={400}
                className="min-h-[44px] pl-9 text-[14px]"
                data-testid="nl-search-input"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                type="submit"
                disabled={isSearching || !queryText.trim()}
                className="min-h-[44px] flex-1 sm:flex-initial"
                data-testid="nl-search-submit"
              >
                {isSearching ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    <span>{t("searchingButton")}</span>
                  </>
                ) : (
                  <span>{t("searchSubmitButton")}</span>
                )}
              </Button>
              {hasAnyFilter(filters) || results ? (
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px]"
                  onClick={() => {
                    setSaveNameDraft(queryText.trim().slice(0, 80));
                    setSaveOpen((open) => !open);
                  }}
                  data-testid="save-search-toggle"
                >
                  <Bookmark className="h-4 w-4" aria-hidden="true" />
                  <span>{t("saveCurrentSearchButton")}</span>
                </Button>
              ) : null}
            </div>
          </form>

          {saveOpen ? (
            <form
              onSubmit={(e) => void handleSaveSearch(e)}
              className="flex flex-col gap-2 rounded-[12px] border border-border bg-surface-muted p-3 sm:flex-row sm:items-end"
              data-testid="save-search-form"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <label
                  htmlFor="saved-search-name-input"
                  className="block text-[12px] font-medium text-text"
                >
                  {t("saveSearchNameLabel")}
                </label>
                <Input
                  id="saved-search-name-input"
                  value={saveNameDraft}
                  onChange={(e) => setSaveNameDraft(e.target.value)}
                  placeholder={t("saveSearchNamePlaceholder")}
                  maxLength={120}
                  className="min-h-[40px]"
                />
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="submit"
                  size="sm"
                  disabled={isSavingSearch || !saveNameDraft.trim()}
                  className="min-h-[40px]"
                  data-testid="save-search-confirm"
                >
                  {isSavingSearch
                    ? t("savingSearchButton")
                    : t("saveSearchConfirmButton")}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => setSaveOpen(false)}
                  className="min-h-[40px]"
                >
                  {t("cancelSaveButton")}
                </Button>
              </div>
            </form>
          ) : null}

          <div className="space-y-1.5">
            <p className="text-[12px] font-medium text-text-muted">
              {t("exampleQueriesHeading")}
            </p>
            <div className="flex flex-wrap gap-2">
              {exampleQueries.map((example) => (
                <button
                  key={example}
                  type="button"
                  onClick={() => void handleParseAndSearch(example)}
                  className="min-h-[40px] rounded-[8px] border border-border bg-surface-muted px-2.5 py-1.5 text-left text-[12px] font-medium text-text transition-colors hover:border-accent hover:bg-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  {example}
                </button>
              ))}
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Editable Filter Chips & Controls */}
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 pb-3">
          <div className="flex flex-wrap items-center gap-2">
            <Filter className="h-4 w-4 text-text-muted" aria-hidden="true" />
            <CardTitle className="text-[16px]">{t("filterChipsHeading")}</CardTitle>
            {parsedMeta ? (
              <Badge variant="neutral">
                {parsedMeta.cached
                  ? t("cachedParseBadge")
                  : parsedMeta.used_llm
                    ? t("llmAssistBadge")
                    : t("deterministicParseBadge")}
              </Badge>
            ) : null}
          </div>
          {hasAnyFilter(filters) ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                setStipendDraft("");
                setParsedMeta(null);
                applyEditedFilters(EMPTY_FILTERS);
              }}
              className="min-h-[36px]"
            >
              {t("clearFiltersButton")}
            </Button>
          ) : null}
        </CardHeader>
        <CardContent className="space-y-4">
          {hasAnyFilter(filters) ? (
            <div className="flex flex-wrap gap-2" data-testid="active-filter-chips">
              {filters.opportunity_type ? (
                <button
                  type="button"
                  onClick={() => applyEditedFilters({ ...filters, opportunity_type: null })}
                  aria-label={t("removeFilterChipAria", {
                    chip:
                      filters.opportunity_type === "internship"
                        ? t("typeChipInternship")
                        : t("typeChipJob"),
                  })}
                  className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full border border-border bg-accent-soft px-3 py-1 text-[12px] font-medium text-text hover:border-accent"
                >
                  <span>
                    {filters.opportunity_type === "internship"
                      ? t("typeChipInternship")
                      : t("typeChipJob")}
                  </span>
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              ) : null}

              {filters.remote_only !== null && filters.remote_only !== undefined ? (
                <button
                  type="button"
                  onClick={() => applyEditedFilters({ ...filters, remote_only: null })}
                  aria-label={t("removeFilterChipAria", {
                    chip: filters.remote_only ? t("remoteChipOnly") : t("remoteChipOnsite"),
                  })}
                  className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full border border-border bg-accent-soft px-3 py-1 text-[12px] font-medium text-text hover:border-accent"
                >
                  <span>
                    {filters.remote_only ? t("remoteChipOnly") : t("remoteChipOnsite")}
                  </span>
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              ) : null}

              {filters.min_stipend_inr !== null && filters.min_stipend_inr !== undefined ? (
                <button
                  type="button"
                  onClick={() => {
                    setStipendDraft("");
                    applyEditedFilters({ ...filters, min_stipend_inr: null });
                  }}
                  aria-label={t("removeFilterChipAria", {
                    chip: t("minStipendChipText", {
                      amount: formatLocalizedNumber(filters.min_stipend_inr, locale),
                    }),
                  })}
                  className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full border border-border bg-accent-soft px-3 py-1 text-[12px] font-medium text-text hover:border-accent"
                >
                  <span>
                    {t("minStipendChipText", {
                      amount: formatLocalizedNumber(filters.min_stipend_inr, locale),
                    })}
                  </span>
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              ) : null}

              {(filters.locations ?? []).map((city) => {
                const label = t("locationChipText", { city });
                return (
                  <button
                    key={`loc-${city}`}
                    type="button"
                    onClick={() => removeLocation(city)}
                    aria-label={t("removeFilterChipAria", { chip: label })}
                    className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full border border-border bg-surface-muted px-3 py-1 text-[12px] font-medium text-text hover:border-accent"
                  >
                    <MapPin className="h-3.5 w-3.5 text-text-muted" aria-hidden="true" />
                    <span>{label}</span>
                    <X className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                );
              })}

              {(filters.skills ?? []).map((skill) => {
                const label = t("skillChipText", { skill });
                return (
                  <button
                    key={`skill-${skill}`}
                    type="button"
                    onClick={() => removeSkill(skill)}
                    aria-label={t("removeFilterChipAria", { chip: label })}
                    className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full border border-border bg-surface-muted px-3 py-1 text-[12px] font-medium text-text hover:border-accent"
                  >
                    <span>{label}</span>
                    <X className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                );
              })}

              {(filters.keywords ?? []).map((kw) => {
                const label = t("keywordChipText", { keyword: kw });
                return (
                  <button
                    key={`kw-${kw}`}
                    type="button"
                    onClick={() => removeKeyword(kw)}
                    aria-label={t("removeFilterChipAria", { chip: label })}
                    className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full border border-border bg-surface-muted px-3 py-1 text-[12px] font-medium text-text hover:border-accent"
                  >
                    <span>{label}</span>
                    <X className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                );
              })}
            </div>
          ) : (
            <p className="text-[13px] text-text-muted">{t("noFiltersActiveNote")}</p>
          )}

          {/* Filter Editor Controls — clean wrapping down to 360px */}
          <div className="grid grid-cols-1 gap-3 border-t border-border pt-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="space-y-1">
              <label htmlFor="filter-type-select" className="block text-[12px] font-medium text-text">
                {t("opportunityTypeLabel")}
              </label>
              <select
                id="filter-type-select"
                value={filters.opportunity_type ?? ""}
                onChange={(e) => {
                  const val = e.target.value;
                  applyEditedFilters({
                    ...filters,
                    opportunity_type:
                      val === "internship" || val === "job" ? val : null,
                  });
                }}
                className="min-h-[40px] w-full rounded-[10px] border border-border bg-surface px-3 text-[13px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <option value="">{t("typeAny")}</option>
                <option value="internship">{t("typeInternship")}</option>
                <option value="job">{t("typeJob")}</option>
              </select>
            </div>

            <div className="space-y-1">
              <label htmlFor="filter-remote-select" className="block text-[12px] font-medium text-text">
                {t("remoteOnlyLabel")}
              </label>
              <select
                id="filter-remote-select"
                value={
                  filters.remote_only === true
                    ? "remote"
                    : filters.remote_only === false
                      ? "onsite"
                      : "any"
                }
                onChange={(e) => {
                  const v = e.target.value;
                  applyEditedFilters({
                    ...filters,
                    remote_only: v === "remote" ? true : v === "onsite" ? false : null,
                  });
                }}
                className="min-h-[40px] w-full rounded-[10px] border border-border bg-surface px-3 text-[13px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <option value="any">{t("remoteAny")}</option>
                <option value="remote">{t("remoteOnly")}</option>
                <option value="onsite">{t("remoteOnsite")}</option>
              </select>
            </div>

            <div className="space-y-1">
              <label htmlFor="filter-location-input" className="block text-[12px] font-medium text-text">
                {t("addLocationLabel")}
              </label>
              <div className="flex gap-1.5">
                <Input
                  id="filter-location-input"
                  list="r1-indian-cities"
                  value={cityDraft}
                  onChange={(e) => setCityDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleAddLocation();
                    }
                  }}
                  placeholder={t("addCityPlaceholder")}
                  className="min-h-[40px] min-w-0 flex-1 text-[13px]"
                />
                <datalist id="r1-indian-cities">
                  {SEARCH_STRINGS.canonicalIndianCities.map((c) => (
                    <option key={c} value={c} />
                  ))}
                </datalist>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleAddLocation}
                  className="min-h-[40px] shrink-0"
                  aria-label={t("addCityAria")}
                >
                  <Plus className="h-4 w-4" aria-hidden="true" />
                </Button>
              </div>
            </div>

            <div className="space-y-1">
              <label htmlFor="filter-stipend-input" className="block text-[12px] font-medium text-text">
                {t("minStipendLabel")}
              </label>
              <div className="flex gap-1.5">
                <Input
                  id="filter-stipend-input"
                  inputMode="numeric"
                  value={stipendDraft}
                  onChange={(e) => setStipendDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleApplyStipend();
                    }
                  }}
                  placeholder={t("minStipendPlaceholder")}
                  className="min-h-[40px] min-w-0 flex-1 text-[13px]"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleApplyStipend}
                  className="min-h-[40px] shrink-0"
                >
                  {t("applyStipendButton")}
                </Button>
              </div>
            </div>
          </div>

          <div className="flex flex-col gap-1.5 sm:flex-row sm:items-end">
            <div className="min-w-0 flex-1 space-y-1">
              <label htmlFor="filter-skill-input" className="block text-[12px] font-medium text-text">
                {t("addSkillLabel")}
              </label>
              <div className="flex gap-1.5">
                <Input
                  id="filter-skill-input"
                  value={skillDraft}
                  onChange={(e) => setSkillDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleAddSkill();
                    }
                  }}
                  placeholder={t("addSkillPlaceholder")}
                  className="min-h-[40px] min-w-0 flex-1 text-[13px]"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleAddSkill}
                  className="min-h-[40px] shrink-0"
                >
                  {t("addSkillButton")}
                </Button>
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Preference Override & Parser Warnings */}
      {results ? (
        <div
          className="flex items-start gap-3 rounded-[12px] border border-border bg-surface-muted px-4 py-3 text-[13px] text-text"
          role="status"
          data-testid="preference-override-banner"
        >
          <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-text-muted" aria-hidden="true" />
          <div className="min-w-0 space-y-0.5">
            <p className="font-semibold text-text">{t("overrideNoticeTitle")}</p>
            <p className="text-text-muted">{results.override_note}</p>
          </div>
        </div>
      ) : null}

      {!hasConfirmedProfile ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-border bg-warning-soft px-4 py-3 text-[13px] text-warning-text">
          <div className="min-w-0 space-y-0.5">
            <p className="font-semibold">{t("unverifiedTitle")}</p>
            <p>{t("unverifiedBody")}</p>
          </div>
          <Button asChild size="sm" variant="outline">
            <Link href="/profile">{t("unverifiedLink")}</Link>
          </Button>
        </div>
      ) : null}

      {parsedMeta?.note ? (
        <div
          className="flex items-start gap-3 rounded-[12px] border border-border bg-warning-soft px-4 py-3 text-[13px] text-warning-text"
          role="status"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <div className="min-w-0">
            <p className="font-semibold">{t("llmNoteHeading")}</p>
            <p>{parsedMeta.note}</p>
          </div>
        </div>
      ) : null}

      {searchError ? (
        <div
          className="flex items-start gap-3 rounded-[12px] border border-danger bg-danger-soft px-4 py-3 text-[13px] text-danger-text"
          role="alert"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <p className="min-w-0 flex-1">{searchError}</p>
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Main Ranked Results Column */}
        <section className="min-w-0 space-y-4 lg:col-span-8" aria-label={t("resultsSectionTitle")}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-sans text-[18px] font-semibold text-text">
              {t("resultsSectionTitle")}
            </h2>
            {results ? (
              <p className="text-[12px] text-text-muted tabular-nums" data-testid="search-results-summary">
                {t("resultsSummary", {
                  shown: formatLocalizedNumber(results.items.length, locale),
                  total: formatLocalizedNumber(results.total, locale),
                  poolSize: formatLocalizedNumber(results.active_job_pool_size, locale),
                  latencyMs: formatLocalizedNumber(results.latency_ms, locale),
                })}
              </p>
            ) : null}
          </div>

          {!results ? (
            <EmptyState
              title={t("initialPromptTitle")}
              description={t("initialPromptDescription")}
            />
          ) : results.items.length === 0 ? (
            <EmptyState
              title={t("resultsEmptyTitle")}
              description={t("resultsEmptyDescription")}
            />
          ) : (
            <div className="space-y-3" data-testid="search-results-list">
              {results.items.map((item) => {
                const jobSummary = toJobSummary(item);
                const applyHref = getSafeExternalUrl(item.apply_url);
                const compText = formatCompensation(jobSummary, locale, {
                  unstated: tMatches("compensationUnstated"),
                  estSuffix: tMatches("estSuffix"),
                  perMonth: tMatches("perMonthSuffix"),
                  perYear: tMatches("perYearSuffix"),
                  lpaSuffix: tMatches("lpaSuffix"),
                });
                const locText = formatLocationLabel(jobSummary, {
                  remoteSuffix: tMatches("remoteSuffix"),
                  remoteIndia: tMatches("remoteIndia"),
                  defaultCountry: tMatches("indiaDefault"),
                });
                const deadlineInfo = formatDeadlineInfo(
                  item.deadline,
                  item.deadline_source,
                  undefined,
                  locale,
                );
                const priorityMeta = formatPriorityMeta(
                  item.priority,
                  item.deadline,
                  item.deadline_source,
                );
                const isSaved = item.user_status === "saved";
                const busy = Boolean(busyJobIds[item.job_id]);

                return (
                  <Card key={item.job_id} data-testid={`search-result-${item.job_id}`}>
                    <CardContent className="space-y-3 p-4">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="flex min-w-0 flex-1 items-start gap-3">
                          <CompanyAvatar company={item.company} />
                          <div className="min-w-0 flex-1 space-y-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <Link
                                href={`/jobs/${item.job_id}`}
                                lang="en"
                                className="break-words text-[16px] font-semibold text-text hover:underline"
                              >
                                {item.title}
                              </Link>
                              <Badge variant={priorityMeta.variant}>
                                {tMatches(priorityMeta.key)}
                              </Badge>
                            </div>
                            <p className="text-[13px] font-medium text-text-muted">
                              <span lang="en">{item.company}</span> · {locText}
                            </p>
                            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-text-muted">
                              <span>{compText}</span>
                              <DeadlineBadge
                                daysRemaining={deadlineInfo.daysRemaining}
                                confidence={deadlineInfo.confidence}
                                formattedDate={deadlineInfo.formattedDate}
                              />
                              <SourceAttribution job={jobSummary} />
                            </div>
                          </div>
                        </div>

                        <div className="flex shrink-0 items-center gap-2">
                          {item.match_score !== null && item.match_score !== undefined ? (
                            <div className="flex items-center gap-2">
                              <FitRing score={item.match_score} />
                              <span className="sr-only">
                                {t("matchPercentLabel", { score: Math.round(item.match_score) })}
                              </span>
                            </div>
                          ) : (
                            <Badge variant="neutral">{t("unscoredBadge")}</Badge>
                          )}
                        </div>
                      </div>

                      {item.reasons.length > 0 ? (
                        <ul className="space-y-1 border-t border-border/70 pt-2.5 text-[13px] text-text-muted">
                          {item.reasons.slice(0, 2).map((reason) => {
                            const c = classifyMatchReason(reason);
                            return (
                              <li key={reason} className="leading-[1.45]">
                                {c.kind === "deterministic"
                                  ? tMatches(`deterministicReasons.${c.key}`, c.params)
                                  : c.text}
                              </li>
                            );
                          })}
                        </ul>
                      ) : null}

                      {item.matched_skills.length > 0 || item.missing_skills.length > 0 ? (
                        <div className="flex flex-wrap gap-1.5">
                          {item.matched_skills.slice(0, 4).map((sk) => (
                            <SkillChip key={`m-${sk}`} name={sk} variant="matched" />
                          ))}
                          {item.missing_skills.slice(0, 2).map((sk) => (
                            <SkillChip key={`x-${sk}`} name={sk} variant="missing" />
                          ))}
                        </div>
                      ) : null}

                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        <Button asChild size="sm" variant="outline" className="min-h-[40px]">
                          <Link href={`/jobs/${item.job_id}`}>{t("viewDetailsLabel")}</Link>
                        </Button>
                        {applyHref ? (
                          <Button asChild size="sm" className="min-h-[40px]">
                            <a href={applyHref} target="_blank" rel="noopener noreferrer">
                              <span>{t("applyOriginalLabel")}</span>
                              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                            </a>
                          </Button>
                        ) : null}
                        <Button
                          type="button"
                          size="sm"
                          variant={isSaved ? "outline" : "ghost"}
                          disabled={busy}
                          onClick={() =>
                            void handleJobStatus(item.job_id, isSaved ? "new" : "saved")
                          }
                          className={cn("min-h-[40px]")}
                        >
                          {isSaved ? (
                            <>
                              <BookmarkCheck className="h-4 w-4" aria-hidden="true" />
                              <span>{t("savedJobLabel")}</span>
                            </>
                          ) : (
                            <>
                              <Bookmark className="h-4 w-4" aria-hidden="true" />
                              <span>{t("saveJobLabel")}</span>
                            </>
                          )}
                        </Button>
                      </div>
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          )}
        </section>

        {/* Saved Searches Panel */}
        <aside className="min-w-0 space-y-3 lg:col-span-4" aria-label={t("savedSearchesTitle")}>
          <Card>
            <CardHeader className="pb-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle className="text-[16px]">{t("savedSearchesTitle")}</CardTitle>
                <Badge variant="neutral">
                  {t("savedSearchesQuota", {
                    count: savedSearches.length,
                    max: maxSavedSearches,
                  })}
                </Badge>
              </div>
              <p className="text-[12px] text-text-muted">{t("savedSearchesSubtitle")}</p>
            </CardHeader>
            <CardContent className="space-y-3">
              {savedSearches.length === 0 ? (
                <p className="text-[13px] text-text-muted">{t("savedSearchesEmpty")}</p>
              ) : (
                <ul className="space-y-2.5" data-testid="saved-searches-list">
                  {savedSearches.map((item) => {
                    const busy = busySavedId === item.id;
                    return (
                      <li
                        key={item.id}
                        className="space-y-2 rounded-[10px] border border-border bg-surface-muted p-3"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="min-w-0 flex-1 space-y-0.5">
                            <p className="break-words text-[13px] font-semibold text-text">
                              {item.name}
                            </p>
                            <p className="break-words text-[12px] text-text-muted">
                              {item.query_text}
                            </p>
                          </div>
                          <Badge variant={item.is_active ? "accent" : "neutral"}>
                            {item.is_active
                              ? t("savedSearchBadgeActive")
                              : t("savedSearchBadgePaused")}
                          </Badge>
                        </div>

                        <div className="flex flex-wrap gap-1.5">
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => handleRunSavedSearch(item)}
                            className="min-h-[36px]"
                          >
                            <Play className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>{t("runSavedButton")}</span>
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() => void handleToggleSavedSearch(item)}
                            className="min-h-[36px]"
                          >
                            {item.is_active ? (
                              <>
                                <BellOff className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>{t("pauseSavedButton")}</span>
                              </>
                            ) : (
                              <>
                                <Bell className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>{t("resumeSavedButton")}</span>
                              </>
                            )}
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() => void handleDeleteSavedSearch(item.id)}
                            aria-label={t("deleteSavedAria", { name: item.name })}
                            className="min-h-[36px] text-danger-text"
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          </Button>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}
