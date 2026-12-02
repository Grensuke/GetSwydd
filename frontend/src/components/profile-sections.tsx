"use client";

import {
  Check,
  Eye,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { useState } from "react";
import {
  Controller,
  useFieldArray,
  useWatch,
  type UseFormReturn,
} from "react-hook-form";

import type { EvidenceTarget } from "@/components/evidence-pane";
import { SkillCombobox } from "@/components/skill-combobox";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import type { SkillTaxonomyItem } from "@/lib/api-client";
import {
  SENIORITY_OPTIONS,
  SKILL_CATEGORIES,
  SKILL_CATEGORY_LABELS,
  type ProfileFormValues,
} from "@/lib/schemas/profile";
import { cn } from "@/lib/utils";

export function SummaryRolesSection({
  form,
}: {
  form: UseFormReturn<ProfileFormValues>;
}) {
  const [roleDraft, setRoleDraft] = useState("");
  const targetRoles = useWatch({ control: form.control, name: "target_roles_suggested" });

  function addRole() {
    const clean = roleDraft.trim();
    if (!clean) return;
    if (targetRoles.some((r) => r.toLowerCase() === clean.toLowerCase())) {
      setRoleDraft("");
      return;
    }
    if (targetRoles.length >= 15) return;
    form.setValue("target_roles_suggested", [...targetRoles, clean], {
      shouldDirty: true,
    });
    setRoleDraft("");
  }

  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <label htmlFor="profile-summary" className="block text-[14px] font-medium text-text">
          Professional summary
        </label>
        <Textarea
          id="profile-summary"
          rows={3}
          placeholder="Concise summary of your degree focus, core stack, and internship experience..."
          {...form.register("summary")}
        />
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <label htmlFor="profile-seniority" className="block text-[14px] font-medium text-text">
            Current stage
          </label>
          <select
            id="profile-seniority"
            className="flex h-11 w-full rounded-[8px] border border-border bg-surface px-3 text-[14px] text-text transition-colors duration-150 focus-visible:border-accent"
            {...form.register("inferred_seniority")}
          >
            <option value="">Not specified</option>
            {SENIORITY_OPTIONS.map((opt) => (
              <option key={opt} value={opt}>
                {opt.charAt(0).toUpperCase() + opt.slice(1)}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="add-target-role" className="block text-[14px] font-medium text-text">
            Target roles ({targetRoles.length}/15)
          </label>
          <div className="flex gap-2">
            <Input
              id="add-target-role"
              value={roleDraft}
              placeholder="e.g. Backend Engineering Intern"
              onChange={(e) => setRoleDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addRole();
                }
              }}
            />
            <Button type="button" variant="outline" onClick={addRole} className="shrink-0">
              <Plus className="h-4 w-4" strokeWidth={1.75} />
              Add
            </Button>
          </div>
        </div>
      </div>

      {targetRoles.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {targetRoles.map((role, idx) => (
            <span
              key={`${role}-${idx}`}
              className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-border bg-surface-muted px-3 py-1 text-[12px] font-medium text-text"
            >
              <span className="truncate">{role}</span>
              <button
                type="button"
                aria-label={`Remove target role ${role}`}
                onClick={() =>
                  form.setValue(
                    "target_roles_suggested",
                    targetRoles.filter((_, i) => i !== idx),
                    { shouldDirty: true },
                  )
                }
                className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-text-muted hover:bg-border/50 hover:text-text cursor-pointer"
              >
                <X className="h-3 w-3" strokeWidth={1.75} />
              </button>
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function SkillsMatrixSection({
  form,
  taxonomy,
  activeSkillName,
  onSelectEvidence,
}: {
  form: UseFormReturn<ProfileFormValues>;
  taxonomy: SkillTaxonomyItem[];
  activeSkillName: string | null;
  onSelectEvidence: (target: EvidenceTarget, openMobileSheet: boolean) => void;
}) {
  const { fields, append, remove, update } = useFieldArray({
    control: form.control,
    name: "skills",
    keyName: "fieldKey",
  });

  const watchedSkills = useWatch({ control: form.control, name: "skills" });
  const existingNames = new Set(watchedSkills.map((s) => s.name.trim().toLowerCase()));
  const acceptedCount = watchedSkills.filter((s) => s.user_confirmed).length;

  const groupedByCategory = SKILL_CATEGORIES.map((category) => ({
    category,
    label: SKILL_CATEGORY_LABELS[category],
    items: fields
      .map((field, index) => ({ field, index, value: watchedSkills[index] ?? field }))
      .filter(({ value }) => value.category === category),
  })).filter((g) => g.items.length > 0);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[13px] text-text-muted">
          Hover or focus a skill to see resume evidence. Toggle{" "}
          <span className="font-medium text-text">Accept</span> on extracted or inferred skills you
          want highlighted as confirmed.
        </p>
        <Badge variant="neutral">
          <span className="font-mono">
            {acceptedCount}/{watchedSkills.length}
          </span>{" "}
          accepted
        </Badge>
      </div>

      <SkillCombobox
        taxonomy={taxonomy}
        existingNames={existingNames}
        onSelectSkill={(picked) => {
          if (existingNames.has(picked.name.toLowerCase())) return;
          append({
            id: null,
            skill_id: picked.skill_id,
            name: picked.name,
            normalized_name: picked.normalized_name,
            category: picked.category,
            evidence: "Added by candidate during profile review",
            evidence_start: null,
            evidence_end: null,
            evidence_found: false,
            source: "explicit",
            confidence: 1.0,
            user_confirmed: true,
          });
        }}
      />

      {groupedByCategory.length === 0 ? (
        <div className="rounded-[10px] border border-dashed border-border bg-surface-muted p-6 text-center text-[14px] text-text-muted">
          No skills listed yet. Search above to add skills from the taxonomy.
        </div>
      ) : (
        <div className="space-y-4">
          {groupedByCategory.map((group) => (
            <div key={group.category} className="space-y-2">
              <h3 className="text-[12px] font-medium tracking-[0.04em] uppercase text-text-muted">
                {group.label}
              </h3>
              <div className="flex flex-wrap gap-2">
                {group.items.map(({ field, index, value }) => {
                  const target: EvidenceTarget = {
                    skillName: value.name,
                    evidence: value.evidence,
                    evidenceStart: value.evidence_start,
                    evidenceEnd: value.evidence_end,
                    evidenceFound: value.evidence_found,
                    source: value.source,
                  };
                  const isFocused = activeSkillName === value.name;
                  const isCustom = value.skill_id === null;
                  const isInferred = value.source === "inferred";

                  return (
                    <div
                      key={field.fieldKey}
                      onMouseEnter={() => onSelectEvidence(target, false)}
                      onFocus={() => onSelectEvidence(target, false)}
                      className={cn(
                        "inline-flex max-w-full items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] transition-colors duration-150",
                        value.user_confirmed
                          ? "border-accent/30 bg-accent-soft text-accent"
                          : isInferred
                            ? "border-dashed border-border bg-surface text-text"
                            : "border-border bg-surface-muted text-text",
                        isFocused && "ring-2 ring-accent/35",
                      )}
                    >
                      <button
                        type="button"
                        aria-pressed={value.user_confirmed}
                        aria-label={
                          value.user_confirmed
                            ? `Accepted skill ${value.name}, click to mark unreviewed`
                            : `Accept skill ${value.name}`
                        }
                        onClick={() =>
                          update(index, { ...value, user_confirmed: !value.user_confirmed })
                        }
                        className={cn(
                          "inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full border transition-colors cursor-pointer",
                          value.user_confirmed
                            ? "border-accent bg-accent text-accent-fg"
                            : "border-border bg-surface text-text-muted hover:border-accent",
                        )}
                      >
                        <Check className="h-3 w-3" strokeWidth={2.25} />
                      </button>

                      <span className="truncate font-medium">
                        {value.normalized_name || value.name}
                      </span>

                      {isInferred ? (
                        <span className="inline-flex items-center gap-0.5 rounded-full bg-warning-soft px-1.5 py-0.5 text-[10px] font-medium text-warning-text">
                          <Sparkles className="h-2.5 w-2.5 text-warning" strokeWidth={1.75} />
                          Inferred
                        </span>
                      ) : null}

                      {isCustom ? (
                        <span className="rounded-full bg-surface px-1.5 py-0.5 text-[10px] font-medium text-text-muted border border-border">
                          Custom
                        </span>
                      ) : null}

                      <button
                        type="button"
                        aria-label={`Inspect evidence for ${value.name}`}
                        onClick={() => onSelectEvidence(target, true)}
                        className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-text-muted hover:bg-surface hover:text-text lg:hidden cursor-pointer"
                      >
                        <Eye className="h-3.5 w-3.5" strokeWidth={1.75} />
                      </button>

                      <button
                        type="button"
                        aria-label={`Remove ${value.name}`}
                        onClick={() => remove(index)}
                        className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-text-muted hover:bg-danger-soft hover:text-danger-text cursor-pointer"
                      >
                        <X className="h-3 w-3" strokeWidth={1.75} />
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function ExperienceProjectsSection({
  form,
}: {
  form: UseFormReturn<ProfileFormValues>;
}) {
  const expArray = useFieldArray({ control: form.control, name: "experience", keyName: "fieldKey" });
  const projArray = useFieldArray({ control: form.control, name: "projects", keyName: "fieldKey" });

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-[16px] font-semibold text-text">Experience &amp; internships</h3>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() =>
              expArray.append({
                company: "",
                role: "",
                start: "",
                end: "",
                summaryText: "",
                skillsUsedText: "",
              })
            }
          >
            <Plus className="h-4 w-4" strokeWidth={1.75} />
            Add experience
          </Button>
        </div>

        {expArray.fields.length === 0 ? (
          <p className="rounded-[8px] border border-border bg-surface-muted p-4 text-[13px] text-text-muted">
            No internships or work experience added yet. Fresher project profiles match internships cleanly.
          </p>
        ) : (
          expArray.fields.map((field, index) => (
            <div
              key={field.fieldKey}
              className="space-y-3 rounded-[10px] border border-border bg-surface-muted p-4"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[12px] font-medium text-text-muted">
                  Experience #{index + 1}
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => expArray.remove(index)}
                  aria-label={`Remove experience ${index + 1}`}
                >
                  <Trash2 className="h-4 w-4 text-danger" strokeWidth={1.75} />
                </Button>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <Input placeholder="Company" {...form.register(`experience.${index}.company`)} />
                <Input placeholder="Role title" {...form.register(`experience.${index}.role`)} />
                <Input
                  placeholder="Start (YYYY-MM)"
                  {...form.register(`experience.${index}.start`)}
                />
                <Input
                  placeholder="End (YYYY-MM or present)"
                  {...form.register(`experience.${index}.end`)}
                />
              </div>
              <Textarea
                rows={2}
                placeholder="Bullet points (one per line)"
                {...form.register(`experience.${index}.summaryText`)}
              />
              <Input
                placeholder="Skills used (comma-separated, e.g. Python, FastAPI)"
                {...form.register(`experience.${index}.skillsUsedText`)}
              />
            </div>
          ))
        )}
      </div>

      <div className="space-y-3 border-t border-border pt-5">
        <div className="flex items-center justify-between">
          <h3 className="text-[16px] font-semibold text-text">Projects</h3>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() =>
              projArray.append({ name: "", description: "", techText: "", linksText: "" })
            }
          >
            <Plus className="h-4 w-4" strokeWidth={1.75} />
            Add project
          </Button>
        </div>

        {projArray.fields.map((field, index) => (
          <div
            key={field.fieldKey}
            className="space-y-3 rounded-[10px] border border-border bg-surface-muted p-4"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-[12px] font-medium text-text-muted">
                Project #{index + 1}
              </span>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => projArray.remove(index)}
                aria-label={`Remove project ${index + 1}`}
              >
                <Trash2 className="h-4 w-4 text-danger" strokeWidth={1.75} />
              </Button>
            </div>
            <Input placeholder="Project name" {...form.register(`projects.${index}.name`)} />
            <Textarea
              rows={2}
              placeholder="Concise description of what you built and the measurable impact"
              {...form.register(`projects.${index}.description`)}
            />
            <div className="grid gap-3 sm:grid-cols-2">
              <Input
                placeholder="Tech stack (comma-separated)"
                {...form.register(`projects.${index}.techText`)}
              />
              <Textarea
                rows={2}
                placeholder="Project https:// links (one per line)"
                {...form.register(`projects.${index}.linksText`)}
              />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function EducationContactSection({
  form,
}: {
  form: UseFormReturn<ProfileFormValues>;
}) {
  const eduArray = useFieldArray({ control: form.control, name: "education", keyName: "fieldKey" });
  const linkArray = useFieldArray({
    control: form.control,
    name: "contact.links",
    keyName: "fieldKey",
  });

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-[16px] font-semibold text-text">Education</h3>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() =>
              eduArray.append({
                institution: "",
                degree: "",
                field_of_study: "",
                start_year: "",
                end_year: "",
                grade: "",
              })
            }
          >
            <Plus className="h-4 w-4" strokeWidth={1.75} />
            Add degree
          </Button>
        </div>

        {eduArray.fields.map((field, index) => (
          <div
            key={field.fieldKey}
            className="space-y-3 rounded-[10px] border border-border bg-surface-muted p-4"
          >
            <div className="flex items-center justify-between">
              <span className="font-mono text-[12px] font-medium text-text-muted">
                Education #{index + 1}
              </span>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => eduArray.remove(index)}
                aria-label={`Remove education ${index + 1}`}
              >
                <Trash2 className="h-4 w-4 text-danger" strokeWidth={1.75} />
              </Button>
            </div>
            <Input
              placeholder="Institution (e.g. NIT Karnataka, Surathkal)"
              {...form.register(`education.${index}.institution`)}
            />
            <div className="grid gap-3 sm:grid-cols-2">
              <Input placeholder="Degree (e.g. B.Tech)" {...form.register(`education.${index}.degree`)} />
              <Input
                placeholder="Branch / Field (e.g. CSE)"
                {...form.register(`education.${index}.field_of_study`)}
              />
              <Input placeholder="Start year" {...form.register(`education.${index}.start_year`)} />
              <Input
                placeholder="Expected graduation year"
                {...form.register(`education.${index}.end_year`)}
              />
            </div>
            <Input
              placeholder="CGPA / Percentage (e.g. 8.84 / 10)"
              {...form.register(`education.${index}.grade`)}
            />
          </div>
        ))}
      </div>

      <div className="space-y-4 border-t border-border pt-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h3 className="text-[16px] font-semibold text-text">Contact details</h3>
            <p className="mt-0.5 flex items-center gap-1.5 text-[12px] text-text-muted">
              <ShieldCheck className="h-3.5 w-3.5 text-success" strokeWidth={1.75} />
              Kept private and excluded from matching prompts and vector embeddings.
            </p>
          </div>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => linkArray.append({ label: "", url: "" })}
          >
            <Plus className="h-4 w-4" strokeWidth={1.75} />
            Add link
          </Button>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <Input placeholder="Full name" {...form.register("contact.full_name")} />
          <Input placeholder="Email" type="email" {...form.register("contact.email")} />
          <Input placeholder="Phone" {...form.register("contact.phone")} />
          <Input placeholder="City / Location" {...form.register("contact.location")} />
        </div>

        {linkArray.fields.map((field, index) => (
          <div key={field.fieldKey} className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <Input
              className="sm:w-40"
              placeholder="Label (e.g. LinkedIn)"
              {...form.register(`contact.links.${index}.label`)}
            />
            <Input
              className="flex-1"
              placeholder="https://..."
              {...form.register(`contact.links.${index}.url`)}
            />
            <Button
              type="button"
              size="sm"
              variant="ghost"
              aria-label={`Remove contact link ${index + 1}`}
              onClick={() => linkArray.remove(index)}
            >
              <Trash2 className="h-4 w-4 text-danger" strokeWidth={1.75} />
            </Button>
          </div>
        ))}
      </div>

      <div className="grid gap-4 border-t border-border pt-5 sm:grid-cols-2">
        <Controller
          control={form.control}
          name="certifications"
          render={({ field }) => (
            <div className="space-y-1.5">
              <label htmlFor="profile-certs" className="block text-[14px] font-medium text-text">
                Certifications (one per line)
              </label>
              <Textarea
                id="profile-certs"
                rows={3}
                value={field.value.join("\n")}
                onChange={(e) => field.onChange(e.target.value.split("\n"))}
              />
            </div>
          )}
        />
        <Controller
          control={form.control}
          name="achievements"
          render={({ field }) => (
            <div className="space-y-1.5">
              <label htmlFor="profile-achievements" className="block text-[14px] font-medium text-text">
                Achievements (one per line)
              </label>
              <Textarea
                id="profile-achievements"
                rows={3}
                value={field.value.join("\n")}
                onChange={(e) => field.onChange(e.target.value.split("\n"))}
              />
            </div>
          )}
        />
      </div>
    </div>
  );
}
