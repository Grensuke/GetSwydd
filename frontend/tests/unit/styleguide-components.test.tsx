import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DeadlineBadge } from "@/components/deadline-badge";
import { FitRing } from "@/components/fit-ring";
import { SkillChip } from "@/components/skill-chip";

describe("M0 design system product components", () => {
  it("renders FitRing with accessible score label", () => {
    render(<FitRing score={92} showLabel />);
    expect(screen.getByRole("img", { name: /Fit score 92 out of 100/i })).toBeInTheDocument();
    expect(screen.getByText("High fit")).toBeInTheDocument();
  });

  it("renders DeadlineBadge with icon+text for urgent and unconfirmed deadlines", () => {
    const { rerender } = render(<DeadlineBadge daysRemaining={0} formattedDate="Today" />);
    expect(screen.getByText(/Closes today/i)).toBeInTheDocument();

    rerender(<DeadlineBadge daysRemaining={null} confidence="none" />);
    expect(screen.getByText(/Deadline unconfirmed/i)).toBeInTheDocument();
  });

  it("renders inferred SkillChip with Inferred tag", () => {
    render(<SkillChip name="Node.js" variant="inferred" />);
    expect(screen.getByText("Node.js")).toBeInTheDocument();
    expect(screen.getByText("Inferred")).toBeInTheDocument();
  });
});
