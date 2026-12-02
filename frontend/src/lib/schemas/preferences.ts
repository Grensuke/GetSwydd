import { z } from "zod";

export const CANONICAL_INDIAN_CITIES = [
  "Bengaluru",
  "Hyderabad",
  "Pune",
  "Delhi NCR",
  "Mumbai",
  "Chennai",
  "Noida",
  "Gurugram",
  "Kolkata",
  "Ahmedabad",
  "Jaipur",
  "Kochi",
  "Thiruvananthapuram",
  "Chandigarh",
  "Indore",
  "Bhubaneswar",
  "Coimbatore",
  "Visakhapatnam",
] as const;

export const SUGGESTED_ROLES = [
  "Software Engineer Intern",
  "Backend Developer",
  "Full Stack Developer",
  "Frontend Developer",
  "Data Science Intern",
  "ML / AI Intern",
  "DevOps / Cloud Intern",
  "Product Analyst Intern",
] as const;

export const REMINDER_DAY_OPTIONS = [7, 5, 3, 2, 1] as const;

const REMOTE_WORDS = new Set(["remote", "wfh", "work from home", "work-from-home", "anywhere"]);

export function isRemoteKeyword(value: string): boolean {
  return REMOTE_WORDS.has(value.trim().toLowerCase());
}

const HHMM_RE = /^([01]\d|2[0-3]):([0-5]\d)$/;

export const preferencesFormSchema = z
  .object({
    opportunity_types: z
      .array(z.enum(["internship", "job"]))
      .min(1, { message: "Select at least one opportunity type." }),
    desired_roles: z.array(z.string().trim().min(1).max(80)).max(15),
    locations: z
      .array(
        z
          .string()
          .trim()
          .min(1)
          .max(80)
          .refine((val) => !isRemoteKeyword(val), {
            message: "Use the 'Open to remote' toggle instead of adding 'Remote' as a city.",
          }),
      )
      .max(15),
    remote_ok: z.boolean(),
    min_stipend_inr: z
      .string()
      .trim()
      .refine((v) => !v || (/^\d+$/.test(v) && Number(v) >= 0 && Number(v) <= 5000000), {
        message: "Enter a whole monthly stipend in ₹ (0 – 50,00,000).",
      }),
    min_salary_inr: z
      .string()
      .trim()
      .refine((v) => !v || (/^\d+$/.test(v) && Number(v) >= 0 && Number(v) <= 100000000), {
        message: "Enter an annual salary in ₹.",
      }),
    graduation_year: z
      .string()
      .trim()
      .refine((v) => !v || (/^\d{4}$/.test(v) && Number(v) >= 2000 && Number(v) <= 2045), {
        message: "Graduation year must be between 2000 and 2045.",
      }),
    notification_channels: z.array(z.enum(["inapp", "email"])),
    digest_time_local: z.string().regex(HHMM_RE, { message: "Use 24-hour HH:MM format." }),
    deadline_reminder_days: z.array(z.number().int()),
    quiet_hours_start: z
      .string()
      .trim()
      .refine((v) => !v || HHMM_RE.test(v), { message: "Use HH:MM format." }),
    quiet_hours_end: z
      .string()
      .trim()
      .refine((v) => !v || HHMM_RE.test(v), { message: "Use HH:MM format." }),
  })
  .refine((data) => Boolean(data.quiet_hours_start) === Boolean(data.quiet_hours_end), {
    message: "Set both quiet hours start and end, or leave both empty.",
    path: ["quiet_hours_end"],
  });

export type PreferencesFormValues = z.infer<typeof preferencesFormSchema>;
