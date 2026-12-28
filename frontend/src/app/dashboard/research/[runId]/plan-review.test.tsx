import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { Schemas } from "@/lib/api/client";
import { PlanReview } from "./plan-review";

const api = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ api }));

const plan = {
  goal: {
    target_count: 20,
    discovery_target: 50,
    districts: ["Warangal", "Hanamkonda"],
    state: "Telangana",
    categories: ["solar_contractor"],
    languages: ["en", "te"],
    requirements: [],
    notes: ["The form is used."],
  },
  queries: [
    { query: "solar installer Warangal", category: "solar_installer", reason: "Finds installers" },
    { query: "solar cleaning Hanamkonda", category: "solar_maintenance", reason: "" },
  ],
  confirmed_at: null,
} as unknown as Schemas["SearchPlan"];
const run = { id: "r1", awaiting: "plan_confirmation" } as unknown as Schemas["RunDetail"];

function show(canEdit = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <PlanReview run={run} plan={plan} canEdit={canEdit} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  api.mockReset();
  api.mockImplementation((path: string) =>
    path === "/goals/options"
      ? Promise.resolve({ query_categories: ["solar_installer", "solar_maintenance"], min_queries: 2, max_queries: 3 })
      : Promise.resolve(run),
  );
});

it("sends the edited plan", async () => {
  show();
  expect(screen.getByText("The form is used.")).toBeInTheDocument();
  await screen.findAllByRole("option", { name: "Solar maintenance" });
  fireEvent.change(screen.getByLabelText("Query 1"), { target: { value: "solar roof fitting Kazipet" } });
  fireEvent.click(screen.getByRole("button", { name: /Confirm plan with 2 queries/ }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/runs/r1/confirm-plan", expect.anything()));
  const body = api.mock.calls.find(([path]) => path === "/runs/r1/confirm-plan")![1].body;
  expect(body.queries[0]).toEqual({ query: "solar roof fitting Kazipet", category: "solar_installer", reason: "" });
});

it("keeps the plan within its limits", async () => {
  show();
  await screen.findAllByRole("option", { name: "Solar maintenance" });
  fireEvent.click(screen.getByRole("button", { name: "Remove query 2" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Keep at least 2 queries.");
  expect(screen.getByRole("button", { name: /Confirm plan/ })).toBeDisabled();
});

it("is read-only for a reviewer", () => {
  show(false);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  expect(screen.getByText("solar installer Warangal")).toBeInTheDocument();
});
