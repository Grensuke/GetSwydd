import type { ProfilePublic, ProfileUpdateRequest } from "@/lib/api-client";
import type { ProfileFormValues } from "@/lib/schemas/profile";

function splitCommaOrNewline(raw: string): string[] {
  return raw
    .split(/[\n,]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function splitLines(raw: string): string[] {
  return raw
    .split("\n")
    .map((item) => item.trim())
    .filter(Boolean);
}

export function profileToFormValues(data: ProfilePublic): ProfileFormValues {
  const { profile, skills } = data;
  const linkEntries = Object.entries(profile.contact.links ?? {}).map(([label, url]) => ({
    label,
    url,
  }));

  return {
    contact: {
      full_name: profile.contact.full_name ?? "",
      email: profile.contact.email ?? "",
      phone: profile.contact.phone ?? "",
      location: profile.contact.location ?? "",
      links: linkEntries,
    },
    summary: profile.summary ?? "",
    inferred_seniority: profile.inferred_seniority ?? "",
    target_roles_suggested: [...(profile.target_roles_suggested ?? [])],
    education: (profile.education ?? []).map((ed) => ({
      institution: ed.institution,
      degree: ed.degree ?? "",
      field_of_study: ed.field_of_study ?? "",
      start_year: ed.start_year !== null && ed.start_year !== undefined ? String(ed.start_year) : "",
      end_year: ed.end_year !== null && ed.end_year !== undefined ? String(ed.end_year) : "",
      grade: ed.grade ?? "",
    })),
    experience: (profile.experience ?? []).map((ex) => ({
      company: ex.company,
      role: ex.role,
      start: ex.start ?? "",
      end: ex.end ?? "",
      summaryText: (ex.summary ?? []).join("\n"),
      skillsUsedText: (ex.skills_used ?? []).join(", "),
    })),
    projects: (profile.projects ?? []).map((proj) => ({
      name: proj.name,
      description: proj.description,
      techText: (proj.tech ?? []).join(", "),
      linksText: (proj.links ?? []).join("\n"),
    })),
    skills: (skills ?? []).map((sk) => ({
      id: sk.id,
      skill_id: sk.skill_id,
      name: sk.raw_name,
      normalized_name: sk.normalized_name,
      category: sk.category,
      evidence: sk.evidence,
      evidence_start: sk.evidence_start ?? null,
      evidence_end: sk.evidence_end ?? null,
      evidence_found: Boolean(sk.evidence_found),
      source: sk.source,
      confidence: sk.confidence,
      user_confirmed: sk.user_confirmed,
    })),
    certifications: [...(profile.certifications ?? [])],
    achievements: [...(profile.achievements ?? [])],
    languages_spoken: [...(profile.languages_spoken ?? [])],
  };
}

export function formValuesToUpdateRequest(
  values: ProfileFormValues,
  target: Pick<ProfilePublic, "id" | "updated_at">,
): ProfileUpdateRequest {
  const linksMap: Record<string, string> = {};
  for (const entry of values.contact.links) {
    const label = entry.label.trim() || "website";
    const url = entry.url.trim();
    if (url && !linksMap[label]) {
      linksMap[label] = url;
    }
  }

  return {
    profile_id: target.id,
    expected_updated_at: target.updated_at,
    contact: {
      full_name: values.contact.full_name.trim() || null,
      email: values.contact.email.trim() || null,
      phone: values.contact.phone.trim() || null,
      location: values.contact.location.trim() || null,
      links: linksMap,
    },
    summary: values.summary.trim() || null,
    inferred_seniority: values.inferred_seniority ? values.inferred_seniority : null,
    target_roles_suggested: values.target_roles_suggested.map((s) => s.trim()).filter(Boolean),
    education: values.education
      .filter((ed) => ed.institution.trim().length > 0)
      .map((ed) => ({
        institution: ed.institution.trim(),
        degree: ed.degree.trim() || null,
        field_of_study: ed.field_of_study.trim() || null,
        start_year: ed.start_year.trim() ? Number.parseInt(ed.start_year.trim(), 10) : null,
        end_year: ed.end_year.trim() ? Number.parseInt(ed.end_year.trim(), 10) : null,
        grade: ed.grade.trim() || null,
      })),
    experience: values.experience
      .filter((ex) => ex.company.trim().length > 0 && ex.role.trim().length > 0)
      .map((ex) => ({
        company: ex.company.trim(),
        role: ex.role.trim(),
        start: ex.start.trim() || null,
        end: ex.end.trim() || null,
        summary: splitLines(ex.summaryText),
        skills_used: splitCommaOrNewline(ex.skillsUsedText),
      })),
    projects: values.projects
      .filter((proj) => proj.name.trim().length > 0)
      .map((proj) => ({
        name: proj.name.trim(),
        description: proj.description.trim(),
        tech: splitCommaOrNewline(proj.techText),
        links: splitLines(proj.linksText),
      })),
    skills: values.skills
      .filter((sk) => sk.name.trim().length > 0)
      .map((sk) => ({
        id: sk.id,
        name: sk.name.trim(),
        category: sk.category,
        evidence: sk.evidence.trim() || null,
        source: sk.source,
        confidence: sk.confidence,
        user_confirmed: sk.user_confirmed,
      })),
    certifications: values.certifications.map((c) => c.trim()).filter(Boolean),
    achievements: values.achievements.map((a) => a.trim()).filter(Boolean),
    languages_spoken: values.languages_spoken.map((l) => l.trim()).filter(Boolean),
  };
}
