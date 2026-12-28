import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { Schemas } from "@/lib/api/client";
import { EvidenceCard } from "./evidence-card";

const evidence = {
  id: "e1",
  claim_type: "geographic_presence",
  claim_value: { town: "Kazipet", district: "Hanamkonda", relation: "has an office in" },
  excerpt: "Main Road, Kazipet",
  source_name: "orbit.example",
  source_url: "https://orbit.example/contact",
  access_mode: "fetched",
  authenticity: "first_party",
  authenticity_basis: "The site carries the name.",
  grounding: "partial",
  grounding_basis: "Only names the place.",
  freshness: "undated",
  evidence_date: null,
  date_basis: "none",
  retrieved_at: "2026-12-29T10:00:00Z",
} as unknown as Schemas["Evidence"];

it("shows the claim, its source and three separate judgments with reasons", () => {
  render(<EvidenceCard evidence={evidence} />);
  expect(screen.getByText("Has an office in Kazipet, Hanamkonda district")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /orbit.example/ })).toHaveAttribute("href", "https://orbit.example/contact");
  for (const text of ["The business itself", "Partly stated", "No date given", "The site carries the name."]) {
    expect(screen.getByText(text)).toBeInTheDocument();
  }
});

it("says when only a search summary was seen", () => {
  render(<EvidenceCard evidence={{ ...evidence, access_mode: "search_snippet" }} />);
  expect(screen.getByText(/page not read/)).toBeInTheDocument();
});

it("marks evidence that speaks against the business and can be linked to", () => {
  render(<EvidenceCard evidence={{ ...evidence, status: "contradicts" }} number={4} />);
  expect(screen.getByText("Counts against it")).toBeInTheDocument();
  expect(screen.getByRole("article")).toHaveAttribute("id", "evidence-e1");
  expect(screen.getByText("4")).toBeInTheDocument();
});
