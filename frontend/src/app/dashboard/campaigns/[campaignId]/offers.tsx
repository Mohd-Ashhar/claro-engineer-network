"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Check, Plus, Trash2, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { FormField } from "@/components/form-field";
import { EmptyState } from "@/components/query-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { api, type Schemas } from "@/lib/api/client";
import { formatRupees } from "@/lib/format";
import { cn } from "@/lib/utils";
import { figures, type OfferForm, type OfferType } from "./campaign-form";

type Campaign = Schemas["CampaignDetail"];
type OfferCheck = Schemas["OfferCheck"];

export function OfferView({ offers }: { offers: Campaign["offers"] }) {
  if (!offers.length) return <EmptyState title="No offer is stored">Edit the campaign to add one.</EmptyState>;
  return (
    <ul className="grid gap-4 md:grid-cols-2">
      {offers.map((o) => (
        <li key={o.offer_type} className="space-y-4 rounded-lg border bg-card p-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-medium">{o.name}</h2>
              <Badge variant="outline">{o.paid_in_cash ? "Paid in cash" : "Not paid in cash"}</Badge>
            </div>
            <p className="text-muted-foreground">{o.offer_description}</p>
          </div>
          <dl className="grid grid-cols-3 gap-3">
            <Figure name="Cost per engineer" value={formatRupees(o.reward_per_engineer)} />
            <Figure name="Engineers" value={o.target_participants} />
            <Figure name="Total" value={formatRupees(o.total_allocated_budget)} />
          </dl>
          {o.eligibility_conditions.length > 0 && (
            <div>
              <h3 className="text-xs text-muted-foreground">Conditions</h3>
              <ul className="list-disc pl-5">
                {o.eligibility_conditions.map((c) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

function Figure({ name, value }: { name: string; value: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{name}</dt>
      <dd className="font-medium tabular-nums">{value}</dd>
    </div>
  );
}

/** Asks the server about the figures in the form. The browser never decides whether an offer is allowed. */
export function useOfferCheck(campaignId: string, offers: OfferForm[] | undefined) {
  const wanted = JSON.stringify(figures(offers ?? []));
  const [asked, setAsked] = useState(wanted);
  useEffect(() => {
    const timer = setTimeout(() => setAsked(wanted), 300);
    return () => clearTimeout(timer);
  }, [wanted]);
  const query = useQuery({
    queryKey: ["offer-check", campaignId, asked],
    queryFn: () => {
      const [first, ...others] = JSON.parse(asked) as Schemas["OfferFigures"][];
      return api<OfferCheck>(`/campaigns/${campaignId}/validate-offer`, {
        method: "POST",
        body: { ...first, other_offers: others },
      });
    },
    enabled: offers !== undefined && asked !== "[]",
    placeholderData: keepPreviousData,
    // The free budget may have changed since.
    staleTime: 0,
  });
  return {
    result: offers?.length ? query.data : undefined,
    error: query.error?.message,
    checking: wanted !== asked || query.isFetching,
  };
}

export function OfferEditor({
  campaign,
  offers,
  check,
  onChange,
}: {
  campaign: Campaign;
  offers: OfferForm[];
  check: ReturnType<typeof useOfferCheck>;
  onChange: (offers: OfferForm[]) => void;
}) {
  const used = new Set(offers.map((o) => o.type));
  const free = campaign.offer_options.filter((o) => o.enabled && !used.has(o.offer_type));
  const edit = (id: number, change: Partial<OfferForm>) =>
    onChange(offers.map((o) => (o.id === id ? { ...o, ...change } : o)));
  return (
    <div className="space-y-4">
      {offers.map((o) => {
        const option = campaign.offer_options.find((x) => x.offer_type === o.type);
        const name = option?.name ?? o.type;
        return (
          <fieldset key={o.id} className="space-y-4 rounded-lg border bg-card p-4">
            <legend className="sr-only">{name}</legend>
            <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-end gap-3 sm:grid-cols-[minmax(0,1fr)_9rem_9rem_auto]">
              <div className="col-span-3 sm:col-span-1">
                <FormField id={`offer-${o.id}-type`} label="Offer">
                  <NativeSelect
                    id={`offer-${o.id}-type`}
                    value={o.type}
                    onChange={(e) => edit(o.id, { type: e.target.value as OfferType })}
                  >
                    {campaign.offer_options.map((x) => (
                      <option
                        key={x.offer_type}
                        value={x.offer_type}
                        disabled={x.offer_type !== o.type && (!x.enabled || used.has(x.offer_type))}
                      >
                        {x.name}
                        {!x.enabled && " (not agreed yet)"}
                      </option>
                    ))}
                  </NativeSelect>
                </FormField>
              </div>
              <FormField id={`offer-${o.id}-reward`} label="Cost per engineer">
                <Input
                  id={`offer-${o.id}-reward`}
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={1000}
                  value={o.reward}
                  onChange={(e) => edit(o.id, { reward: e.target.value })}
                />
              </FormField>
              <FormField id={`offer-${o.id}-participants`} label="Engineers">
                <Input
                  id={`offer-${o.id}-participants`}
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={1000}
                  value={o.participants}
                  onChange={(e) => edit(o.id, { participants: e.target.value })}
                />
              </FormField>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={`Remove ${name}`}
                onClick={() => onChange(offers.filter((x) => x.id !== o.id))}
              >
                <Trash2 />
              </Button>
            </div>
            {option && (
              <p className="text-xs text-muted-foreground">
                {option.what} {option.paid_in_cash ? "Paid in cash." : "The cost is internal and is never stated in a message."}
              </p>
            )}
            <FormField id={`offer-${o.id}-description`} label="Description">
              <Textarea
                id={`offer-${o.id}-description`}
                rows={2}
                maxLength={500}
                value={o.description}
                onChange={(e) => edit(o.id, { description: e.target.value })}
              />
            </FormField>
            <Conditions
              // A condition that was dropped from the settings can still be stored with the offer.
              options={[...new Set([...campaign.conditions, ...o.conditions])]}
              chosen={o.conditions}
              onChange={(conditions) => edit(o.id, { conditions })}
            />
          </fieldset>
        );
      })}
      <Button
        type="button"
        variant="outline"
        disabled={!free.length}
        onClick={() =>
          onChange([
            ...offers,
            {
              id: Math.max(-1, ...offers.map((o) => o.id)) + 1,
              type: free[0].offer_type,
              description: free[0].what,
              reward: "",
              participants: "",
              conditions: campaign.conditions,
            },
          ])
        }
      >
        <Plus /> Add offer
      </Button>
      <OfferVerdict check={check} empty={!offers.length} />
    </div>
  );
}

function Conditions({
  options,
  chosen,
  onChange,
}: {
  options: string[];
  chosen: string[];
  onChange: (conditions: string[]) => void;
}) {
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">Conditions</legend>
      {options.map((c) => (
        <label key={c} className="flex items-start gap-2">
          <input
            type="checkbox"
            className="mt-0.5 size-4 accent-primary"
            checked={chosen.includes(c)}
            onChange={(e) => onChange(options.filter((x) => (x === c ? e.target.checked : chosen.includes(x))))}
          />
          {c}
        </label>
      ))}
    </fieldset>
  );
}

function OfferVerdict({ check, empty }: { check: ReturnType<typeof useOfferCheck>; empty: boolean }) {
  if (empty) return <Verdict problems={["A campaign needs at least one offer."]} />;
  if (check.error) return <Verdict problems={[check.error]} />;
  if (!check.result) return <p role="status">Checking the limits…</p>;
  const { result } = check;
  return (
    <div className={cn("transition-opacity", check.checking && "opacity-50")}>
      <Verdict problems={result.problems.map((p) => p.message)}>
        {formatRupees(result.reward_per_engineer)} per engineer and {formatRupees(result.required_budget)} in total.{" "}
        {formatRupees(result.remaining_budget)} of the budget is left after this campaign.
      </Verdict>
    </div>
  );
}

function Verdict({ problems, children }: { problems: string[]; children?: React.ReactNode }) {
  const good = !problems.length;
  const Icon = good ? Check : TriangleAlert;
  return (
    <div role="status" className="flex gap-2 rounded-lg border bg-card p-3">
      <Icon aria-hidden className={cn("mt-0.5 size-4 shrink-0", good ? "text-emerald-700" : "text-destructive")} />
      <div className="space-y-1">
        <p className="font-medium">{good ? "Both limits are kept" : "This cannot be saved"}</p>
        {good ? <p className="text-muted-foreground">{children}</p> : problems.map((p) => <p key={p}>{p}</p>)}
      </div>
    </div>
  );
}

/** Both limits next to the figures. While editing, the figures come from the live check. */
export function BudgetView({ budget, live }: { budget: Campaign["budget"]; live?: OfferCheck }) {
  const perEngineer = Number(live?.reward_per_engineer ?? budget.reward_per_engineer);
  const required = Number(live?.required_budget ?? budget.required);
  const left = Number(live?.remaining_budget ?? budget.remaining_after);
  const free = left + required;
  const waiting = Number(budget.others_awaiting);
  const rows = [
    ["Limit for all campaigns", budget.total_limit],
    ["Committed to approved campaigns", budget.committed],
    ["Left if this campaign is approved", left],
    ["Asked for by other waiting campaigns", waiting],
  ] as const;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        <Limit name="Cost per engineer, all offers together" value={perEngineer} limit={Number(budget.reward_limit)} />
        <Limit name="This campaign, of the free budget" value={required} limit={free} />
      </div>
      <dl className="divide-y rounded-lg border bg-card">
        {rows.map(([name, value]) => (
          <div key={name} className="flex justify-between gap-4 px-4 py-2">
            <dt className="text-muted-foreground">{name}</dt>
            <dd className="font-medium tabular-nums">{formatRupees(value)}</dd>
          </div>
        ))}
      </dl>
      {waiting > left && left >= 0 && (
        <p>The waiting campaigns need {formatRupees(waiting - left)} more than is left, so not all of them can be approved.</p>
      )}
      <p className="text-muted-foreground">
        The database keeps both limits, whatever a person or the AI enters. It checks them again on approval.
      </p>
    </div>
  );
}

function Limit({ name, value, limit }: { name: string; value: number; limit: number }) {
  const over = value > limit;
  return (
    <section className="space-y-3 rounded-lg border bg-card p-4">
      <h2 className="text-sm font-medium">{name}</h2>
      <p>
        <span className={cn("text-xl font-semibold tabular-nums", over && "text-destructive")}>{formatRupees(value)}</span>{" "}
        <span className="text-muted-foreground">of {formatRupees(limit)}</span>
      </p>
      <div aria-hidden className="h-2 overflow-hidden rounded-full bg-muted">
        <div
          className={cn("h-full", over ? "bg-destructive" : "bg-primary")}
          style={{ width: `${limit > 0 ? Math.min((value / limit) * 100, 100) : value > 0 ? 100 : 0}%` }}
        />
      </div>
      <p className={over ? "text-destructive" : "text-muted-foreground"}>{over ? "Over the limit" : "Within the limit"}</p>
    </section>
  );
}
