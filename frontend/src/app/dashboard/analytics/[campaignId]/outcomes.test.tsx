import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { Schemas } from "@/lib/api/client";
import { ResponseFigures } from "../responses";
import { Outcomes } from "./outcomes";
import { Recommendations } from "./recommendations";

const api = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ api, ApiError: class extends Error {} }));

const response: Schemas["Response"] = {
  testers: 2,
  tests: 2,
  opened: 2,
  joined: 1,
  ignored: 1,
  join_rate: 50,
  confidence: "preliminary",
  registrations: 0,
};
const data: Schemas["CampaignAnalytics"] = {
  campaign_id: "c1",
  campaign_name: "Installer invitation",
  can_record: true,
  response,
  offers: [
    {
      offer_type: "joining_kit",
      name: "Joining kit",
      campaigns: 1,
      tests: 2,
      joined: 1,
      join_rate: 50,
      named_most_important: 1,
    },
  ],
  events: [
    {
      id: "e1",
      tester_identifier: "T01",
      event_type: "joined",
      offer_type: "joining_kit",
      comment: "The kit helps.",
      created_at: "2026-12-29T00:00:00Z",
    },
  ],
};
const suggestions: Schemas["Recommendations"] = {
  items: [
    {
      id: "r1",
      recommendation: "Put the joining kit first.",
      observation: "The person who joined named the kit.",
      figures: { testers: 2, joining_kit_named_most_important: 1 },
      sample_size: 2,
      confidence_level: "preliminary",
      created_at: "2026-12-29T00:00:00Z",
    },
  ],
  analysis: "idle",
  error: null,
  new_outcomes: false,
};

const show = (element: React.ReactNode) =>
  render(<QueryClientProvider client={new QueryClient()}>{element}</QueryClientProvider>);

beforeEach(() => {
  api.mockReset();
  api.mockResolvedValue(data);
});

it("marks a rate from a small sample", () => {
  const { rerender } = render(<ResponseFigures response={response} />);
  expect(screen.getByText("50%")).toBeInTheDocument();
  expect(screen.getByText("Small sample, first impression only")).toBeInTheDocument();
  rerender(<ResponseFigures response={{ ...response, testers: 0, join_rate: null, confidence: null }} />);
  expect(screen.getByText(/there is no joining rate/)).toBeInTheDocument();
});

it("records an outcome only for a numbered tester who agreed", async () => {
  show(<Outcomes data={data} canOperate />);
  const save = screen.getByRole("button", { name: "Record outcome" });
  fireEvent.change(screen.getByLabelText("Tester"), { target: { value: "Ravi" } });
  fireEvent.click(screen.getByRole("checkbox"));
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Tester"), { target: { value: "t02" } });
  fireEvent.change(screen.getByLabelText("What they did"), { target: { value: "ignored" } });
  fireEvent.click(save);
  await waitFor(() =>
    expect(api).toHaveBeenCalledWith("/campaigns/c1/events", {
      method: "POST",
      body: {
        tester_identifier: "T02",
        event_type: "ignored",
        tester_consented: true,
        offer_type: null,
        comment: null,
      },
    }),
  );
  // Another person has to agree for themselves.
  await waitFor(() => expect(screen.getByRole("checkbox")).not.toBeChecked());
});

it("lets only operators change outcomes", () => {
  show(<Outcomes data={data} canOperate={false} />);
  expect(screen.getByText("The kit helps.")).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("shows what a suggestion rests on, and does not pay twice for the same outcomes", async () => {
  api.mockResolvedValue(suggestions);
  show(<Recommendations campaignId="c1" canOperate />);
  expect(await screen.findByText("Put the joining kit first.")).toBeInTheDocument();
  expect(screen.getByText("Named the joining kit").nextSibling).toHaveTextContent("1");
  expect(screen.getByText("Small sample, first impression only")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Analyse outcomes" })).toBeDisabled();
});
