import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { Schemas } from "@/lib/api/client";
import { CampaignView } from "./campaign-view";

const api = vi.hoisted(() => vi.fn());
const role = vi.hoisted(() => ({ canOperate: true }));
vi.mock("@/lib/api/client", () => ({ api }));
vi.mock("@/lib/session", () => ({ usePermissions: () => role }));

const offer = (offer_type: string, name: string, reward: string, enabled = true) => ({
  offer_type,
  name,
  enabled,
  what: `${name} in short.`,
  paid_in_cash: false,
  offer_description: `${name} for engineers.`,
  reward_per_engineer: reward,
  target_participants: 10,
  total_allocated_budget: String(Number(reward) * 10),
  eligibility_conditions: ["Works in the area"],
});
const kit = offer("joining_kit", "Joining kit", "500.00");
const training = offer("training_support", "Training support", "400.00");
const campaign = {
  id: "c1",
  run_id: "r1",
  version: 3,
  campaign_name: "Installer invitation",
  segment_name: "Solar contractors and installers",
  segment_description: "Businesses that install solar systems.",
  audience_size: 2,
  status: "pending_approval",
  open_problems: 0,
  proposed_budget: "5000.00",
  can_change: true,
  goal: "Find 20 installers",
  campaign_angle: "Local work",
  value_proposition: "A kit",
  target_audience: "Installers",
  campaign_objective: "Twenty engineers",
  rationale: "They install systems.",
  problems: [],
  audience: [],
  messages: (["en", "te"] as const).flatMap((language) => [
    {
      language,
      message_type: "initial_outreach",
      subject: language === "en" ? "Join us" : "చేరండి",
      message_body: language === "en" ? "Register at {link}" : "నమోదు {link}",
      follow_up_body: "Again {link}",
      generated_by_ai: true,
      updated_at: "2026-12-29T00:00:00Z",
    },
    { language, message_type: "invitation", subject: null, message_body: "Welcome", generated_by_ai: true },
  ]),
  offers: [kit],
  offer_options: [kit, training, offer("faster_payment", "Faster payment", "100", false)],
  conditions: ["Works in the area"],
  budget: {
    required: "5000.00",
    reward_per_engineer: "500.00",
    reward_limit: "1000",
    total_limit: "50000",
    committed: "0",
    remaining: "50000",
    remaining_after: "45000",
    others_awaiting: "46000",
  },
} as unknown as Schemas["CampaignDetail"];
const allowed = { valid: true, required_budget: "5000", remaining_budget: "45000", reward_per_engineer: "500", problems: [] };

function show(change: Partial<Schemas["CampaignDetail"]> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <CampaignView campaign={{ ...campaign, ...change }} />
    </QueryClientProvider>,
  );
}
const open = (tab: string) => fireEvent.click(screen.getByRole("tab", { name: tab }));
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const sent = (path: string) => api.mock.calls.filter(([p]) => p === path).map(([, options]) => options);

beforeEach(() => {
  role.canOperate = true;
  api.mockReset();
  api.mockImplementation((path: string) => Promise.resolve(path.endsWith("validate-offer") ? allowed : campaign));
});

it("shows both languages with the place of the link", () => {
  show();
  open("English message");
  expect(screen.getByText("Join us")).toBeInTheDocument();
  expect(screen.getByText("registration link")).toBeInTheDocument();
  open("Telugu message");
  expect(screen.getByText("చేరండి").closest("[lang]")).toHaveAttribute("lang", "te");
});

it("sends only what a person changed, with the version they saw", async () => {
  show();
  press("Edit");
  expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  open("English message");
  fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "Join the network" } });
  // The form is kept while moving between tabs.
  open("Overview");
  fireEvent.change(screen.getByLabelText("Angle"), { target: { value: "Close to home" } });
  press("Save changes");
  await waitFor(() => expect(sent("/campaigns/c1")).toHaveLength(1));
  expect(sent("/campaigns/c1")[0]).toEqual({
    method: "PATCH",
    body: {
      version: 3,
      campaign_angle: "Close to home",
      messages: [
        {
          language: "en",
          message_type: "initial_outreach",
          subject: "Join the network",
          message_body: "Register at {link}",
          follow_up_body: "Again {link}",
        },
      ],
    },
  });
  await waitFor(() => expect(screen.getByRole("button", { name: "Edit" })).toBeInTheDocument());
});

it("keeps the form and shows the reason when saving fails", async () => {
  show();
  press("Edit");
  fireEvent.change(screen.getByLabelText("Angle"), { target: { value: "Close to home" } });
  api.mockRejectedValue(new Error("The campaign changed after you opened it."));
  press("Save changes");
  expect(await screen.findByRole("alert")).toHaveTextContent("The campaign changed after you opened it.");
  expect(screen.getByLabelText("Angle")).toHaveValue("Close to home");
});

it("does not save offers the server refuses", async () => {
  show();
  press("Edit");
  open("Offer structure");
  expect(screen.getByRole("option", { name: /Faster payment/ })).toBeDisabled();
  await screen.findByText("Both limits are kept");
  api.mockResolvedValue({ ...allowed, valid: false, problems: [{ code: "x", message: "The limit is ₹1,000." }] });
  press("Add offer");
  const added = within(screen.getByRole("group", { name: "Training support" }));
  fireEvent.change(added.getByLabelText("Cost per engineer"), { target: { value: "600" } });
  fireEvent.change(added.getByLabelText("Engineers"), { target: { value: "5" } });
  expect(await screen.findByText("The limit is ₹1,000.")).toBeInTheDocument();
  const last = sent("/campaigns/c1/validate-offer").at(-1);
  expect(last.body).toEqual({
    offer_type: "joining_kit",
    reward_per_engineer: 500,
    target_participants: 10,
    other_offers: [{ offer_type: "training_support", reward_per_engineer: 600, target_participants: 5 }],
  });
  expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
});

it("lists open problems and holds back a draft that has them", () => {
  show({ status: "draft", open_problems: 1, problems: [{ code: "promise", message: "This promises an income." }] });
  expect(screen.getByRole("alert")).toHaveTextContent("This promises an income.");
  expect(screen.getByRole("button", { name: "Submit for approval" })).toBeDisabled();
});

it("submits a sound draft with its version", async () => {
  show({ status: "draft" });
  press("Submit for approval");
  await waitFor(() => expect(sent("/campaigns/c1/submit")).toEqual([{ method: "POST", body: { version: 3 } }]));
});

it("shows both limits and that the waiting campaigns do not all fit", () => {
  show();
  open("Budget validation");
  expect(screen.getAllByText("Within the limit")).toHaveLength(2);
  expect(screen.getByText(/need ₹1,000 more than is left/)).toBeInTheDocument();
});

it("cannot be changed by a reviewer or after a decision", () => {
  role.canOperate = false;
  show();
  expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  role.canOperate = true;
  show({ status: "approved", can_change: false });
  expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
});
