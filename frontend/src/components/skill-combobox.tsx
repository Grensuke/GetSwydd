"use client";

import { Plus } from "lucide-react";
import { useMemo, useState, type KeyboardEvent } from "react";
import { useTranslations } from "next-intl";

import type { SkillCategory, SkillTaxonomyItem } from "@/lib/api-client";
import { SKILL_CATEGORY_LABELS } from "@/lib/schemas/profile";
import { Input } from "@/components/ui/input";

export function SkillCombobox({
  taxonomy,
  existingNames,
  onSelectSkill,
}: {
  taxonomy: SkillTaxonomyItem[];
  existingNames: Set<string>;
  onSelectSkill: (skill: {
    name: string;
    category: SkillCategory;
    skill_id: string | null;
    normalized_name: string | null;
  }) => void;
}) {
  const t = useTranslations("profile");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);

  const suggestions = useMemo(() => {
    const clean = query.trim().toLowerCase();
    if (!clean) {
      return taxonomy.slice(0, 8);
    }
    return taxonomy
      .filter((item) => {
        if (item.canonical_name.toLowerCase().includes(clean)) return true;
        return item.aliases.some((alias) => alias.toLowerCase().includes(clean));
      })
      .slice(0, 8);
  }, [query, taxonomy]);

  const trimmed = query.trim();
  const exactMatch = useMemo(() => {
    const clean = trimmed.toLowerCase();
    return taxonomy.find(
      (item) =>
        item.canonical_name.toLowerCase() === clean ||
        item.aliases.some((alias) => alias.toLowerCase() === clean),
    );
  }, [trimmed, taxonomy]);

  function addItem(payload: {
    name: string;
    category: SkillCategory;
    skill_id: string | null;
    normalized_name: string | null;
  }) {
    onSelectSkill(payload);
    setQuery("");
    setOpen(false);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      setOpen(false);
      return;
    }
    if (event.key === "Enter" && trimmed) {
      event.preventDefault();
      if (exactMatch) {
        addItem({
          name: exactMatch.canonical_name,
          category: exactMatch.category,
          skill_id: exactMatch.id,
          normalized_name: exactMatch.canonical_name,
        });
      } else if (suggestions.length === 1 && suggestions[0]) {
        const only = suggestions[0];
        addItem({
          name: only.canonical_name,
          category: only.category,
          skill_id: only.id,
          normalized_name: only.canonical_name,
        });
      } else {
        addItem({
          name: trimmed,
          category: "other",
          skill_id: null,
          normalized_name: null,
        });
      }
    }
  }

  return (
    <div className="relative">
      <div className="flex flex-col gap-2 sm:flex-row">
        <Input
          type="text"
          value={query}
          aria-label={t("skillSearchAria")}
          placeholder={t("skillSearchPh")}
          onFocus={() => setOpen(true)}
          onBlur={() => {
            window.setTimeout(() => setOpen(false), 160);
          }}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onKeyDown={handleKeyDown}
        />
        {trimmed ? (
          <button
            type="button"
            onClick={() =>
              exactMatch
                ? addItem({
                    name: exactMatch.canonical_name,
                    category: exactMatch.category,
                    skill_id: exactMatch.id,
                    normalized_name: exactMatch.canonical_name,
                  })
                : addItem({
                    name: trimmed,
                    category: "other",
                    skill_id: null,
                    normalized_name: null,
                  })
            }
            className="inline-flex h-11 shrink-0 items-center justify-center gap-1.5 rounded-[8px] border border-border bg-surface-muted px-3.5 text-[14px] font-medium text-text hover:bg-border/40 cursor-pointer"
          >
            <Plus className="h-4 w-4" strokeWidth={1.75} />
            {t("addSelectedSkillBtn", { name: exactMatch ? exactMatch.canonical_name : `"${trimmed}"` })}
          </button>
        ) : null}
      </div>

      {open && (suggestions.length > 0 || trimmed) ? (
        <ul
          role="listbox"
          aria-label={t("skillSuggestionsAria")}
          className="absolute z-30 mt-1.5 max-h-60 w-full overflow-y-auto rounded-[10px] border border-border bg-surface p-1 shadow-[var(--shadow-float)]"
        >
          {suggestions.map((item) => {
            const alreadyAdded = existingNames.has(item.canonical_name.toLowerCase());
            return (
              <li key={item.id}>
                <button
                  type="button"
                  disabled={alreadyAdded}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() =>
                    addItem({
                      name: item.canonical_name,
                      category: item.category,
                      skill_id: item.id,
                      normalized_name: item.canonical_name,
                    })
                  }
                  className="flex w-full items-center justify-between rounded-[8px] px-3 py-2 text-left text-[14px] text-text hover:bg-surface-muted disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                >
                  <span className="truncate font-medium">{item.canonical_name}</span>
                  <span className="ml-2 shrink-0 text-[12px] text-text-muted">
                    {alreadyAdded ? t("skillAddedState") : SKILL_CATEGORY_LABELS[item.category]}
                  </span>
                </button>
              </li>
            );
          })}
          {trimmed && !exactMatch ? (
            <li>
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() =>
                  addItem({
                    name: trimmed,
                    category: "other",
                    skill_id: null,
                    normalized_name: null,
                  })
                }
                className="flex w-full items-center justify-between rounded-[8px] border-t border-border px-3 py-2 text-left text-[14px] text-accent hover:bg-accent-soft cursor-pointer"
              >
                <span>{t("addCustomSkillBtn", { name: trimmed })}</span>
                <span className="text-[12px]">{t("customBadge")}</span>
              </button>
            </li>
          ) : null}
        </ul>
      ) : null}
    </div>
  );
}
