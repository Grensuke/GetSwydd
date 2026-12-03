import { z } from "zod";

export const SKILL_CATEGORIES = [
  "language",
  "framework",
  "database",
  "tool",
  "cloud",
  "concept",
  "soft_skill",
  "other",
] as const;

export const SENIORITY_OPTIONS = ["student", "fresher", "junior", "mid", "senior"] as const;

export const SKILL_CATEGORY_LABELS: Record<(typeof SKILL_CATEGORIES)[number], string> = {
  language: "Languages",
  framework: "Frameworks & Libraries",
  database: "Databases",
  tool: "Developer Tools",
  cloud: "Cloud & DevOps",
  concept: "Core Concepts",
  soft_skill: "Soft Skills",
  other: "Other Skills",
};

export const linkEntrySchema = z.object({
  label: z.string().trim().min(1, { message: "Add a label (e.g. GitHub, Portfolio)." }).max(60),
  url: z
    .string()
    .trim()
    .url({ message: "Enter a valid URL starting with https://." })
    .max(300),
});

export const educationFormSchema = z.object({
  institution: z.string().trim().min(2, { message: "Institution name is required." }).max(180),
  degree: z.string().trim().max(120),
  field_of_study: z.string().trim().max(120),
  start_year: z.string().trim(),
  end_year: z.string().trim(),
  grade: z.string().trim().max(40),
});

export const experienceFormSchema = z.object({
  company: z.string().trim().min(1, { message: "Company name is required." }).max(140),
  role: z.string().trim().min(1, { message: "Role title is required." }).max(140),
  start: z
    .string()
    .trim()
    .refine((val) => !val || /^\d{4}-(0[1-9]|1[0-2])$/.test(val), {
      message: "Use YYYY-MM format (e.g. 2025-05).",
    }),
  end: z
    .string()
    .trim()
    .refine(
      (val) =>
        !val ||
        val.toLowerCase() === "present" ||
        /^\d{4}-(0[1-9]|1[0-2])$/.test(val),
      { message: "Use YYYY-MM format or 'present'." },
    ),
  summaryText: z.string().max(1200),
  skillsUsedText: z.string().max(400),
});

export const projectFormSchema = z.object({
  name: z.string().trim().min(1, { message: "Project name is required." }).max(140),
  description: z.string().trim().min(2, { message: "Add a short project summary." }).max(800),
  techText: z.string().max(400),
  linksText: z.string().max(900),
});

export const editableSkillSchema = z.object({
  id: z.string().nullable(),
  skill_id: z.string().nullable(),
  name: z.string().trim().min(1, { message: "Skill name cannot be empty." }).max(128),
  normalized_name: z.string().nullable(),
  category: z.enum(SKILL_CATEGORIES),
  evidence: z.string().max(200),
  evidence_start: z.number().nullable(),
  evidence_end: z.number().nullable(),
  evidence_found: z.boolean(),
  source: z.enum(["explicit", "inferred"]),
  confidence: z.number().min(0).max(1),
  user_confirmed: z.boolean(),
});

export const profileFormSchema = z.object({
  contact: z.object({
    full_name: z.string().trim().max(160),
    email: z
      .string()
      .trim()
      .refine((v) => !v || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v), {
        message: "Enter a valid email address.",
      }),
    phone: z.string().trim().max(24),
    location: z.string().trim().max(140),
    links: z.array(linkEntrySchema),
  }),
  summary: z.string().max(1200),
  inferred_seniority: z.union([z.enum(SENIORITY_OPTIONS), z.literal("")]),
  target_roles_suggested: z.array(z.string().trim().min(1).max(80)).max(15),
  education: z.array(educationFormSchema),
  experience: z.array(experienceFormSchema),
  projects: z.array(projectFormSchema),
  skills: z.array(editableSkillSchema),
  certifications: z.array(z.string().trim().min(1).max(200)),
  achievements: z.array(z.string().trim().min(1).max(240)),
  languages_spoken: z.array(z.string().trim().min(1).max(60)),
});

export type ProfileFormValues = z.infer<typeof profileFormSchema>;
