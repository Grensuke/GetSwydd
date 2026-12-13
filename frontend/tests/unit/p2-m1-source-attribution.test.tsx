import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { OpportunityCard } from "@/components/opportunity-card";
import { OpportunityDetailPanel } from "@/components/opportunity-detail-panel";
import { MOCK_JOB_DETAIL, MOCK_MATCH_ITEMS } from "@/lib/mocks/matches-m7";

describe("P2-M1 Source Attribution UI", () => {
  it("shows required Jobs by Adzuna link and omits Greenhouse/Lever/manual noise on official & CSV jobs", () => {
    const adzunaItem = MOCK_MATCH_ITEMS[1]!;
    const greenhouseItem = {
      ...MOCK_MATCH_ITEMS[0]!,
      job: {
        ...MOCK_MATCH_ITEMS[0]!.job,
        source_attribution: "Stripe",
        origin: "official_api" as const,
        source_label: null,
      },
    };
    const manualItem = {
      ...MOCK_MATCH_ITEMS[2]!,
      job: {
        ...MOCK_MATCH_ITEMS[2]!.job,
        source_attribution: "Placement Cell",
        origin: "manual_csv" as const,
        source_label: null,
      },
    };

    render(
      <div>
        <OpportunityCard item={adzunaItem} onStatusChange={vi.fn()} />
        <OpportunityCard item={greenhouseItem} onStatusChange={vi.fn()} />
        <OpportunityCard item={manualItem} onStatusChange={vi.fn()} />
      </div>,
    );

    const adzunaLink = screen.getByRole("link", { name: "Jobs by Adzuna" });
    expect(adzunaLink).toHaveAttribute("href", "https://www.adzuna.in");
    expect(screen.queryByText(/Greenhouse/i)).toBeNull();
    expect(screen.queryByText(/Added manually/i)).toBeNull();
    expect(screen.queryByText(/Placement Cell/i)).toBeNull();
  });

  it("renders non-official user_capture source_label on cards and detail views", () => {
    const capturedItem = {
      ...MOCK_MATCH_ITEMS[0]!,
      job: {
        ...MOCK_MATCH_ITEMS[0]!.job,
        origin: "user_capture" as const,
        source_label: "Source: Unstop",
        source_attribution: null,
      },
    };
    const capturedDetail = {
      ...MOCK_JOB_DETAIL,
      job: capturedItem.job,
      match: capturedItem,
    };

    render(
      <div>
        <OpportunityCard item={capturedItem} onStatusChange={vi.fn()} />
        <OpportunityDetailPanel detail={capturedDetail} onStatusChange={vi.fn()} />
      </div>,
    );

    expect(screen.getAllByText(/Source: Unstop/).length).toBeGreaterThanOrEqual(2);
  });
});
