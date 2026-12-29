import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { Schemas } from "@/lib/api/client";
import { JoinView } from "./join-view";

const mocks = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(
      readonly status: number,
      readonly code: string,
      message: string,
    ) {
      super(message);
    }
  }
  return { api: vi.fn(), ApiError };
});
const { api, ApiError } = mocks;
vi.mock("@/lib/api/client", () => mocks);

const both = (en: string, te: string) => ({ en, te });
const page: Schemas["JoinPage"] = {
  about: both("About Claro.", "క్లారో గురించి."),
  invitation: { en: "Work with us near you.", te: "మాతో కలిసి పని చేయండి." },
  offers: [
    {
      offer_type: "joining_kit",
      name: both("Joining kit", "జాయినింగ్ కిట్"),
      description: "A kit with basic tools.",
      conditions: [both("Works in the area", "ఈ ప్రాంతంలో పని చేయాలి")],
      limited_to: 10,
      still_open: true,
    },
    {
      offer_type: "training_support",
      name: both("Training support", "శిక్షణ సహాయం"),
      description: "Two days of training.",
      conditions: [],
      limited_to: 1,
      still_open: false,
    },
  ],
  state: "Telangana",
  districts: ["Warangal", "Hanamkonda"],
  services: [
    { key: "installation", name: both("Solar panel installation", "ఇన్‌స్టాలేషన్") },
    { key: "maintenance", name: both("Maintenance and repair", "నిర్వహణ") },
  ],
  privacy: { en: ["We store what you enter here."], te: ["వివరాలను భద్రపరుస్తాము."] },
  consent: both("I have read this notice.", "నేను చదివాను."),
  consent_version: "v1",
};
const registered = { display_name: "Ravi S", points: [{ reason: "joined", points: 50 }, { reason: "solar_experience", points: 30 }] };

const calls = () => api.mock.calls.filter(([path]) => path === "/join/tok/register").map(([, options]) => options);
const type = (name: string, value: string) => fireEvent.change(screen.getByLabelText(name), { target: { value } });

async function show() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <JoinView token="tok" />
    </QueryClientProvider>,
  );
  await screen.findByRole("heading", { level: 1 });
}
function fill() {
  type("Full name", "Ravi Sample");
  type("Leaderboard name", "Ravi S");
  type("You are", "engineer");
  type("Years of experience", "4");
  fireEvent.click(screen.getByLabelText(/I have worked on solar/));
  fireEvent.click(screen.getByLabelText("Solar panel installation"));
}
const agree = () => fireEvent.click(screen.getByLabelText("I have read this notice."));
const send = () => fireEvent.click(screen.getByRole("button", { name: "Register" }));

beforeEach(() => {
  window.scrollTo = vi.fn();
  api.mockReset();
  api.mockImplementation((path: string) => Promise.resolve(path.endsWith("/register") ? registered : page));
});

it("shows the invitation, the limits of each offer and the notice", async () => {
  await show();
  expect(screen.getByText("Work with us near you.")).toBeInTheDocument();
  expect(screen.getByText("For at most 10 engineers")).toBeInTheDocument();
  expect(screen.getByText("All places are taken")).toBeInTheDocument();
  expect(screen.getByText("We store what you enter here.")).toBeInTheDocument();
  expect(screen.getByLabelText("I have read this notice.")).not.toBeChecked();
});

it("switches the whole page to Telugu and keeps what was typed", async () => {
  await show();
  type("Full name", "Ravi Sample");
  fireEvent.click(screen.getByRole("button", { name: "తెలుగు" }));
  expect(screen.getByRole("main")).toHaveAttribute("lang", "te");
  expect(screen.getByText("మాతో కలిసి పని చేయండి.")).toBeInTheDocument();
  expect(screen.getByLabelText("పూర్తి పేరు")).toHaveValue("Ravi Sample");
  expect(screen.getByRole("option", { name: "వరంగల్" })).toHaveValue("Warangal");
  // This sentence exists in English only.
  expect(screen.getByText("A kit with basic tools.")).toHaveAttribute("lang", "en");
});

it("does not register anyone who has not agreed", async () => {
  await show();
  fill();
  send();
  expect(await screen.findByText("To register, you have to agree to this.")).toBeInTheDocument();
  expect(calls()).toHaveLength(0);
});

it("says what is missing, in the chosen language", async () => {
  await show();
  send();
  expect(await screen.findByText("Enter your full name.")).toBeInTheDocument();
  expect(screen.getByLabelText("Full name")).toHaveAccessibleDescription("Enter your full name.");
  fireEvent.click(screen.getByRole("button", { name: "తెలుగు" }));
  expect(screen.getByText("మీ పూర్తి పేరు రాయండి.")).toBeInTheDocument();
});

it("sends the form without an account and shows the points of the server", async () => {
  await show();
  fill();
  agree();
  send();
  expect(await screen.findByText("You have joined, Ravi S")).toBeInTheDocument();
  expect(screen.getByText("80 points")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "See the leaderboard" })).toHaveAttribute("href", "/network/leaderboard");
  expect(calls()).toEqual([
    {
      method: "POST",
      anonymous: true,
      body: {
        submission_id: expect.stringMatching(/^[0-9a-f-]{36}$/),
        full_name: "Ravi Sample",
        display_name: "Ravi S",
        business_name: null,
        member_type: "engineer",
        district: "Warangal",
        state: "Telangana",
        years_experience: 4,
        solar_experience: true,
        services: ["installation"],
        consent_given: true,
        consent_version: "v1",
      },
    },
  ]);
});

it("sends the same submission again after a lost answer", async () => {
  await show();
  fill();
  agree();
  api.mockRejectedValueOnce(new ApiError(0, "network_error", "x"));
  send();
  expect(await screen.findByText(/Check your connection/)).toBeInTheDocument();
  send();
  await screen.findByText("You have joined, Ravi S");
  const [first, second] = calls();
  expect(second.body.submission_id).toBe(first.body.submission_id);
});

it("asks again for agreement when the notice has changed", async () => {
  await show();
  fill();
  agree();
  api.mockRejectedValueOnce(new ApiError(409, "consent_outdated", "x"));
  api.mockResolvedValueOnce({ ...page, consent_version: "v2", privacy: { en: ["A new sentence."], te: [] } });
  send();
  expect(await screen.findByText("A new sentence.")).toBeInTheDocument();
  await waitFor(() => expect(screen.getByLabelText("I have read this notice.")).not.toBeChecked());
  expect(screen.getByLabelText("Full name")).toHaveValue("Ravi Sample");
});

it("explains a link that does not work", async () => {
  api.mockRejectedValue(new ApiError(404, "invitation_not_found", "x"));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <JoinView token="wrong" />
    </QueryClientProvider>,
  );
  expect(await screen.findByText(/This invitation does not work/)).toBeInTheDocument();
});
