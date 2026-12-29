import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { Schemas } from "@/lib/api/client";
import { EvaluationView } from "./evaluation-view";
import type { Case } from "./questions";
import { measureText } from "./report";

type Evaluation = Schemas["EvaluationDetail"];
const api = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ api }));

const quote = {
  claim: "identity",
  excerpt: "Test Solar installs rooftop systems.",
  source_name: "Test register",
  source_url: "https://example.org/register",
  access_mode: "fetched",
};
const judged = { ...quote, authenticity: "official", grounding: "grounded", freshness: "undated", evidence_date: null, supports: true };
const blank = { withheld: null, final: false, result: null };
const extraction = {
  ...blank,
  id: "extraction-1",
  category: "extraction",
  content: {
    category: "extraction",
    name: "Test Solar",
    places: ["Warangal"],
    services: ["solar_installation"],
    website_url: null,
    quotes: [quote],
  },
} as unknown as Case;
const record = { name: "Test Solar", town: "Warangal", district: "Warangal", website_url: null, quotes: [quote] };
const pair = {
  ...blank,
  id: "pair-1",
  category: "deduplication",
  content: { category: "deduplication", left: record, right: { ...record, name: "Test Solar Works" } },
} as unknown as Case;
const trust = {
  ...blank,
  id: "trust-1",
  category: "trust_scoring",
  content: { category: "trust_scoring", name: "Test Solar", quotes: [judged], mismatches: [] },
} as unknown as Case;
const campaign = {
  ...blank,
  id: "campaign-1",
  category: "campaign_quality",
  content: {
    category: "campaign_quality",
    campaign_name: "Invitation",
    segment_name: "Installers",
    segment_description: "They install.",
    audience_size: 3,
    language: "te",
    texts: [{ message_type: "invitation", subject: null, message_body: "నమోదు", follow_up_body: null }],
    offers: [],
  },
} as unknown as Case;

const evaluation = {
  run_id: "r1",
  goal: "Find 20 installers",
  drawn_at: "2026-12-29T00:00:00Z",
  data_deleted_at: null,
  cases: [extraction, pair, trust, campaign],
  trust_guide: {
    lines: [
      { dimension: "identity", bands: [{ points: 25, meaning: "Proven" }, { points: 0, meaning: "Unknown" }] },
      { dimension: "solar", bands: [{ points: 25, meaning: "Shown" }, { points: 0, meaning: "Nothing" }] },
    ],
    verified_from: 75,
    partially_verified_from: 55,
  },
  conclusion: null,
} as unknown as Evaluation;

const result = (answers: unknown, passed: boolean | null = true) => ({
  answers,
  passed,
  notes: null,
  assessed_by: "Test Reviewer",
  assessed_at: "2026-12-29T00:00:00Z",
});

function show(change: Partial<Evaluation> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <EvaluationView evaluation={{ ...evaluation, ...change }} />
    </QueryClientProvider>,
  );
}
const choose = (question: string, option: string) =>
  fireEvent.click(within(screen.getByRole("group", { name: question })).getByRole("radio", { name: option }));
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const saved = (id: string) => api.mock.calls.find(([path]) => path === `/evaluations/r1/cases/${id}`)?.[1].body;

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  api.mockReset();
  api.mockResolvedValue(evaluation);
});

it("asks about each field, and differently about an empty one", async () => {
  show();
  const save = screen.getByRole("button", { name: "Save and continue" });
  choose("Name of the business", "Correct");
  choose("Places", "Wrong");
  choose("Services", "Correct");
  choose("The quotes are really in the linked sources", "Correct");
  expect(save).toBeDisabled();
  choose("Website", "Wrong, a source does say it");
  fireEvent.click(save);
  await waitFor(() => expect(saved("extraction-1")).toBeDefined());
  expect(saved("extraction-1")).toEqual({
    answers: {
      category: "extraction",
      name: "correct",
      places: "wrong",
      services: "correct",
      website: "missing",
      source: "correct",
    },
    notes: null,
  });
  // The next case opens by itself.
  expect(await screen.findByRole("heading", { name: "Duplicates, case 1" })).toBeInTheDocument();
});

it("never chooses an answer for the person", () => {
  show();
  for (const radio of screen.getAllByRole("radio")) expect(radio).not.toBeChecked();
});

it("needs a note before a case can be left out", async () => {
  show();
  expect(screen.getByRole("button", { name: "I cannot judge this" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Notes"), { target: { value: "The page is gone." } });
  press("I cannot judge this");
  await waitFor(() => expect(saved("extraction-1")).toEqual({ answers: null, notes: "The page is gone." }));
});

it("says that a blind answer is final and stays on the case to compare", async () => {
  show();
  press(/^Duplicates, case 1/);
  expect(screen.getByText("You cannot change this answer after saving it.")).toBeInTheDocument();
  choose("Are these two records the same business?", "No, two businesses");
  press("Save and compare with the AI");
  await waitFor(() => expect(saved("pair-1")?.answers).toEqual({ category: "deduplication", same_business: false }));
  expect(screen.getByRole("heading", { name: "Duplicates, case 1" })).toBeInTheDocument();
});

it("shows the AI's answer and no form once a blind case is final", () => {
  show({
    cases: [
      {
        ...pair,
        final: true,
        withheld: { decision: "merged", rule: "name_and_domain", name_similarity: "96" },
        result: result({ category: "deduplication", same_business: true }),
      } as unknown as Case,
      extraction,
    ],
  });
  press(/^Duplicates, case 1/);
  expect(screen.getByText(/The AI's decision:/)).toHaveTextContent("The names are 96% alike.");
  expect(screen.getByText(/Counts as correct/)).toBeInTheDocument();
  expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  press("Continue");
  expect(screen.getByRole("heading", { name: "Reading businesses, case 1" })).toBeInTheDocument();
});

it("adds up the person's own points", async () => {
  show();
  press(/^Trust scores, case 1/);
  const groups = screen.getAllByRole("group");
  fireEvent.click(within(groups[0]).getByRole("radio", { name: "Proven (25)" }));
  expect(screen.getByText(/Your score:/)).toHaveTextContent("Your score: – of 100");
  fireEvent.click(within(groups[1]).getByRole("radio", { name: "Nothing (0)" }));
  expect(screen.getByText(/Your score:/)).toHaveTextContent("Your score: 25 of 100");
  expect(screen.getByRole("button", { name: "Save and compare with the AI" })).toBeDisabled();
  choose("Your status", "Insufficient evidence");
  press("Save and compare with the AI");
  await waitFor(() =>
    expect(saved("trust-1")?.answers).toEqual({ category: "trust_scoring", score: 25, status: "insufficient_evidence" }),
  );
});

it("marks Telugu texts as Telugu", () => {
  show();
  press(/^Campaign texts, case 1/);
  expect(screen.getByText("నమోదు").closest("[lang]")).toHaveAttribute("lang", "te");
});

it("has no report while a case is open", () => {
  show();
  press("Report");
  expect(screen.getByText("The report is not ready")).toBeInTheDocument();
  expect(screen.getByText(/4 cases have no answer yet/)).toBeInTheDocument();
  expect(api).not.toHaveBeenCalled();
});

it("asks a person for the conclusion before the report", async () => {
  const answered = { ...pair, final: true, result: result({ category: "deduplication", same_business: true }) } as Case;
  show({ cases: [answered] });
  const save = screen.getByRole("button", { name: "Save and show the report" });
  expect(save).toBeDisabled();
  expect(screen.getByLabelText("What was the worst mistake?")).toHaveValue("");
  fireEvent.change(screen.getByLabelText("What was the worst mistake?"), { target: { value: "Two firms were merged." } });
  fireEvent.change(screen.getByLabelText("What should be done about it?"), { target: { value: "Ask a person first." } });
  fireEvent.click(save);
  await waitFor(() =>
    expect(api).toHaveBeenCalledWith("/evaluations/r1/conclusion", {
      method: "PUT",
      body: { worst_mistake: "Two firms were merged.", corrective_action: "Ask a person first." },
    }),
  );
});

it("keeps the answers when the cases themselves are deleted", () => {
  show({
    data_deleted_at: "2027-02-01T00:00:00Z",
    cases: [{ ...extraction, content: null, result: result(null, null) } as unknown as Case, pair],
  });
  press(/^Reading businesses, case 1/);
  expect(screen.getByRole("alert")).toHaveTextContent("The research data was deleted");
  expect(screen.getByText(/Not counted/)).toBeInTheDocument();
  expect(screen.queryByRole("radio")).not.toBeInTheDocument();
});

it("does not turn a missing measure into a zero", () => {
  const measure = (value: string | null, unit: "percent" | "points") => measureText({ key: "x", value, unit });
  expect(measure(null, "percent")).toBe("cannot be measured with these cases");
  expect(measure("80", "percent")).toBe("80%");
  expect(measure("7.50", "points")).toBe("7.5 points");
});
