import type {
  PreferencesPublic,
  ProfilePublic,
  ProfileVersionItem,
  SkillTaxonomyItem,
} from "@/lib/api-client";

export const MOCK_RESUME_EXTRACTED_TEXT = `ROHAN KULKARNI
rohan.kulkarni@iitp.ac.in | +91 9820411223 | Bengaluru, Karnataka
LinkedIn: https://linkedin.com/in/rohan-kulkarni-dev | GitHub: https://github.com/rohankulkarni

EDUCATION
Bachelor of Technology in Computer Science and Engineering (Expected 2027)
National Institute of Technology Karnataka, Surathkal
CGPA: 8.84 / 10.0

EXPERIENCE
Backend Engineering Intern — Razorpay Fintech Labs (Bengaluru) | 2025-05 to 2025-07
• Designed idempotent webhook consumers in Python and FastAPI processing 45k daily events with PostgreSQL row-level locks.
• Built Redis-free background retry queues and Grafana latency alerts reducing P99 timeouts by 32%.

PROJECTS
CampusPulse — Real-Time Placement & Coding Tracker (https://github.com/rohankulkarni/campuspulse)
Built with Next.js, TypeScript, Tailwind CSS, FastAPI, and pgvector semantic matching for 1,200+ students.

SKILLS
Languages: Python, TypeScript, C++, SQL
Frameworks: FastAPI, Next.js, React
Databases & Cloud: PostgreSQL, pgvector, Docker, AWS EC2

ACHIEVEMENTS & CERTIFICATIONS
• Winner, Smart India Hackathon 2024 (Student Innovation Track)
• AWS Certified Cloud Practitioner`;

export const MOCK_PROFILE_DRAFT: ProfilePublic = {
  id: "22222222-2222-2222-2222-222222222222",
  resume_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
  version_number: 2,
  confirmed_by_user: false,
  confirmed_at: null,
  is_active: false,
  embedding_model: null,
  embedding_dim: null,
  has_embedding: false,
  created_at: "2026-12-03T01:10:00Z",
  updated_at: "2026-12-03T01:10:00Z",
  profile: {
    contact: {
      full_name: "Rohan Kulkarni",
      email: "rohan.kulkarni@iitp.ac.in",
      phone: "+91 9820411223",
      location: "Bengaluru, Karnataka",
      links: {
        linkedin: "https://linkedin.com/in/rohan-kulkarni-dev",
        github: "https://github.com/rohankulkarni",
      },
    },
    summary:
      "B.Tech CSE undergraduate experienced with Python, FastAPI, PostgreSQL, and Next.js backend systems.",
    education: [
      {
        institution: "National Institute of Technology Karnataka, Surathkal",
        degree: "Bachelor of Technology",
        field_of_study: "Computer Science and Engineering",
        start_year: 2023,
        end_year: 2027,
        grade: "8.84 / 10.0",
      },
    ],
    experience: [
      {
        company: "Razorpay Fintech Labs",
        role: "Software Engineering Intern — Distributed Systems & Cloud Infrastructure",
        start: "2025-05",
        end: "2025-07",
        summary: [
          "Designed idempotent webhook consumers in Python and FastAPI processing 45k daily events with PostgreSQL row-level locks.",
          "Built background retry queues and latency alerts reducing P99 timeouts by 32%.",
        ],
        skills_used: ["Python", "FastAPI", "PostgreSQL"],
      },
    ],
    projects: [
      {
        name: "CampusPulse — Real-Time Placement & Coding Tracker",
        description:
          "Built semantic placement feed and coding leaderboard for 1,200+ Indian engineering students.",
        tech: ["Next.js", "TypeScript", "FastAPI", "pgvector"],
        links: ["https://github.com/rohankulkarni/campuspulse"],
      },
    ],
    skills: [],
    certifications: ["AWS Certified Cloud Practitioner"],
    achievements: ["Winner, Smart India Hackathon 2024 (Student Innovation Track)"],
    languages_spoken: ["English", "Hindi", "Marathi"],
    inferred_seniority: "student",
    target_roles_suggested: [
      "Software Engineering Intern — Distributed Systems & Cloud Infrastructure",
      "Backend Developer Intern",
      "Full Stack Developer",
    ],
  },
  skills: [
    {
      id: "s1",
      skill_id: "tax-python",
      raw_name: "Python",
      normalized_name: "Python",
      category: "language",
      evidence: "Python and FastAPI processing 45k daily events",
      evidence_start: 332,
      evidence_end: 380,
      evidence_found: true,
      source: "explicit",
      confidence: 0.98,
      user_confirmed: true,
    },
    {
      id: "s2",
      skill_id: "tax-fastapi",
      raw_name: "FastAPI",
      normalized_name: "FastAPI",
      category: "framework",
      evidence: "Python and FastAPI processing 45k daily events",
      evidence_start: 332,
      evidence_end: 380,
      evidence_found: true,
      source: "explicit",
      confidence: 0.97,
      user_confirmed: true,
    },
    {
      id: "s3",
      skill_id: "tax-postgres",
      raw_name: "PostgreSQL",
      normalized_name: "PostgreSQL",
      category: "database",
      evidence: "with PostgreSQL row-level locks",
      evidence_start: 381,
      evidence_end: 412,
      evidence_found: true,
      source: "explicit",
      confidence: 0.95,
      user_confirmed: false,
    },
    {
      id: "s4",
      skill_id: "tax-rest",
      raw_name: "Webhook Idempotency",
      normalized_name: "REST API",
      category: "concept",
      evidence: "Designed idempotent webhook consumers in Python",
      evidence_start: 290,
      evidence_end: 337,
      evidence_found: true,
      source: "inferred",
      confidence: 0.78,
      user_confirmed: false,
    },
    {
      id: "s5",
      skill_id: null,
      raw_name: "pgvector",
      normalized_name: null,
      category: "database",
      evidence: "Added by candidate during profile review",
      evidence_start: null,
      evidence_end: null,
      evidence_found: false,
      source: "explicit",
      confidence: 1.0,
      user_confirmed: true,
    },
  ],
};

export const MOCK_PROFILE_VERSIONS: ProfileVersionItem[] = [
  {
    id: MOCK_PROFILE_DRAFT.id,
    resume_id: MOCK_PROFILE_DRAFT.resume_id,
    resume_filename: "Rohan_Kulkarni_SDE_v2.pdf",
    resume_version_number: 2,
    version_number: 2,
    confirmed_by_user: false,
    confirmed_at: null,
    is_active: false,
    skill_count: 5,
    has_embedding: false,
    created_at: "2026-12-03T01:10:00Z",
    updated_at: "2026-12-03T01:10:00Z",
  },
  {
    id: "11111111-1111-1111-1111-111111111111",
    resume_id: "99999999-9999-9999-9999-999999999999",
    resume_filename: "Rohan_Kulkarni_v1.pdf",
    resume_version_number: 1,
    version_number: 1,
    confirmed_by_user: true,
    confirmed_at: "2026-12-02T14:20:00Z",
    is_active: true,
    skill_count: 4,
    has_embedding: true,
    created_at: "2026-12-02T14:18:00Z",
    updated_at: "2026-12-02T14:20:00Z",
  },
];

export const MOCK_PREFERENCES: PreferencesPublic = {
  user_id: "00000000-0000-0000-0000-000000000001",
  is_saved: false,
  opportunity_types: ["internship", "job"],
  desired_roles: ["Software Engineer Intern", "Backend Developer"],
  locations: ["Bengaluru", "Hyderabad", "Pune"],
  remote_ok: true,
  min_stipend_inr: 25000,
  min_salary_inr: 1000000,
  graduation_year: 2027,
  notification_channels: ["inapp", "email"],
  digest_time_local: "08:00",
  deadline_reminder_days: [3, 1],
  quiet_hours_start: "22:30",
  quiet_hours_end: "07:00",
  ui_language: "en",
  updated_at: null,
};

export const MOCK_TAXONOMY: SkillTaxonomyItem[] = [
  { id: "tax-python", canonical_name: "Python", category: "language", aliases: ["py"] },
  { id: "tax-ts", canonical_name: "TypeScript", category: "language", aliases: ["TS"] },
  { id: "tax-fastapi", canonical_name: "FastAPI", category: "framework", aliases: [] },
  { id: "tax-nextjs", canonical_name: "Next.js", category: "framework", aliases: ["NextJS"] },
  { id: "tax-postgres", canonical_name: "PostgreSQL", category: "database", aliases: ["Postgres"] },
  { id: "tax-docker", canonical_name: "Docker", category: "tool", aliases: [] },
];
