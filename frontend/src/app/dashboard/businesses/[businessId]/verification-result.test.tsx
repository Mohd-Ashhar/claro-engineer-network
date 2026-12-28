import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import type { Schemas } from "@/lib/api/client";
import { VerificationResult } from "./verification-result";

const line = (dimension: string, points: number, maximum: number, basis: string, evidence_ids: string[]) => ({
  dimension,
  points,
  maximum,
  basis,
  band: "x",
  reason: `Reason for ${dimension}.`,
  evidence_ids,
});

const result = {
  id: "v2",
  run_id: "r2",
  goal: "Find installers",
  status: "needs_review",
  status_reason: "Two websites present themselves as this business.",
  evidence_trust_score: "76.00",
  partnership_fit_score: "73.00",
  trust_breakdown: [line("identity", 20, 20, "evidenced", ["e2", "e1", "gone"]), line("recency", 0, 15, "unknown", [])],
  fit_breakdown: [line("readiness", 0, 10, "negative", ["e2"])],
  summary: null,
  mismatches: [{ kind: "second_website", material: true, description: "copy.example may be a copy.", evidence_ids: [] }],
  missing_evidence: ["A dated sign of recent work"],
  recommendation: "A person should settle the mismatch.",
  scoring_version: "1.0",
  verified_at: "2026-12-29T10:00:00Z",
} as Schemas["Verification"];
const numbers = new Map([
  ["e1", 1],
  ["e2", 2],
]);

it("shows both scores, and links every point to its evidence", () => {
  render(<VerificationResult results={[result]} numbers={numbers} />);
  expect(screen.getByText("Needs review")).toBeInTheDocument();
  expect(screen.getByLabelText("Evidence trust: 76 of 100")).toBeInTheDocument();
  expect(screen.getByLabelText("Partnership fit: 73 of 100")).toBeInTheDocument();

  const identity = screen.getByText("Identity").closest("li")!;
  expect(within(identity).getByText("20 of 20")).toBeInTheDocument();
  const links = within(identity).getAllByRole("link");
  expect(links.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
    ["1", "#evidence-e1"],
    ["2", "#evidence-e2"],
  ]);
});

it("tells missing information apart from evidence against the business", () => {
  render(<VerificationResult results={[result]} numbers={numbers} />);
  expect(screen.getByText("How recent").closest("li")).toHaveTextContent("Unknown. Reason for recency.");
  expect(screen.getByText("Ready to work").closest("li")).toHaveTextContent("Evidence against it. Reason for readiness.");
  expect(screen.getByText("copy.example may be a copy.")).toBeInTheDocument();
  expect(screen.getByText("A dated sign of recent work")).toBeInTheDocument();
});

it("keeps earlier results and says when there are none", () => {
  const { rerender } = render(
    <VerificationResult results={[result, { ...result, id: "v1", run_id: "r1", status: "verified" }]} numbers={numbers} />,
  );
  const earlier = screen.getByText("Earlier results").parentElement!;
  expect(within(earlier).getByText("Verified")).toBeInTheDocument();
  expect(within(earlier).getByRole("link")).toHaveAttribute("href", "/dashboard/research/r1");
  rerender(<VerificationResult results={[]} numbers={numbers} />);
  expect(screen.getByText("Not checked in depth")).toBeInTheDocument();
});
