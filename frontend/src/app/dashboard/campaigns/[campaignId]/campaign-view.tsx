"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/dashboard-shell";
import { FormField } from "@/components/form-field";
import { EmptyState } from "@/components/query-state";
import { Score } from "@/components/score";
import { StatusBadge } from "@/components/status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { api, type Schemas } from "@/lib/api/client";
import { formatDate, formatRupees } from "@/lib/format";
import { label } from "@/lib/labels";
import { usePermissions } from "@/lib/session";
import {
  type CampaignForm,
  type Language,
  type MessageForm,
  missing,
  offersChanged,
  TEXTS,
  type TextKey,
  toForm,
  toUpdate,
} from "./campaign-form";
import { DecisionButtons, DecisionHistory, ReasonGiven } from "./decision";
import { FollowUpEditor, FollowUpView, MessageEditor, MessageView } from "./messages";
import { BudgetView, OfferEditor, OfferView, useOfferCheck } from "./offers";
import { RegistrationLink, Registrations } from "./registrations";

type Campaign = Schemas["CampaignDetail"];
/** The campaign as it was when editing began, and the form. */
type Draft = { version: number; before: CampaignForm; now: CampaignForm };

const TABS = [
  ["overview", "Overview"],
  ["audience", "Target audience"],
  ["en", "English message"],
  ["te", "Telugu message"],
  ["follow-up", "Follow-up"],
  ["offers", "Offer structure"],
  ["budget", "Budget validation"],
  ["rationale", "AI rationale"],
] as const;

export function CampaignView({ campaign }: { campaign: Campaign }) {
  const { canOperate, canReview } = usePermissions();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft | null>(null);
  const check = useOfferCheck(campaign.id, draft?.now.offers);

  function changed(updated: Campaign) {
    queryClient.setQueryData(["campaign", campaign.id], updated);
    for (const key of ["campaigns", "budget", "dashboard", "analytics", "run"]) void queryClient.invalidateQueries({ queryKey: [key] });
  }
  const save = useMutation({
    mutationFn: (body: Schemas["CampaignUpdate"]) => api<Campaign>(`/campaigns/${campaign.id}`, { method: "PATCH", body }),
    onSuccess: (updated) => {
      changed(updated);
      setDraft(null);
      toast.success(updated.open_problems ? "Saved. Some problems are still open." : "Saved");
    },
  });
  const submit = useMutation({
    mutationFn: () =>
      api<Campaign>(`/campaigns/${campaign.id}/submit`, { method: "POST", body: { version: campaign.version } }),
    onSuccess: (updated) => {
      changed(updated);
      toast.success("Submitted for approval");
    },
    onError: (error) => {
      toast.error(error.message);
      void queryClient.invalidateQueries({ queryKey: ["campaign", campaign.id] });
    },
  });

  function startEditing() {
    const form = toForm(campaign);
    save.reset();
    setDraft({ version: campaign.version, before: form, now: form });
  }
  const edit = (change: Partial<CampaignForm>) => setDraft((d) => d && { ...d, now: { ...d.now, ...change } });
  const editMessage = (language: Language, change: Partial<MessageForm>) =>
    setDraft(
      (d) =>
        d && {
          ...d,
          now: { ...d.now, messages: { ...d.now.messages, [language]: { ...d.now.messages[language], ...change } } },
        },
    );
  const form = draft?.now;
  const canSubmit = campaign.status === "draft" || campaign.status === "needs_revision";
  const released = ["approved", "paused", "completed"].includes(campaign.status);
  const link = campaign.registration_link?.url;

  return (
    <>
      <PageHeader
        title={campaign.campaign_name}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={campaign.status} />
            {campaign.segment_name} · {campaign.audience_size} {campaign.audience_size === 1 ? "business" : "businesses"} ·{" "}
            {formatRupees(campaign.proposed_budget)}
          </span>
        }
        actions={
          !draft && (
            <>
              {canOperate && campaign.can_change && (
                <Button variant="outline" onClick={startEditing}>
                  Edit
                </Button>
              )}
              {canOperate && canSubmit && (
                <Button disabled={submit.isPending || campaign.open_problems > 0} onClick={() => submit.mutate()}>
                  Submit for approval
                </Button>
              )}
              {canReview && campaign.status === "pending_approval" && (
                <DecisionButtons campaign={campaign} onDecided={changed} />
              )}
            </>
          )
        }
      />
      {campaign.problems.length > 0 && (
        <Alert variant="destructive">
          <AlertTitle>This campaign cannot be approved yet</AlertTitle>
          <AlertDescription>
            <ul className="list-disc space-y-1 pl-5">
              {campaign.problems.map((p) => (
                <li key={p.message}>{p.message}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
      <ReasonGiven campaign={campaign} />
      {campaign.data_deleted_at && (
        <Alert>
          <AlertTitle>The data behind this campaign was deleted on {formatDate(campaign.data_deleted_at)}</AlertTitle>
          <AlertDescription>
            Its businesses and registrations are gone. The texts, offers and decisions stay.
          </AlertDescription>
        </Alert>
      )}
      <RegistrationLink campaign={campaign} onChanged={changed} />
      <Tabs defaultValue="overview" className="gap-4">
        <div className="overflow-x-auto">
          <TabsList>
            {TABS.map(([value, text]) => (
              <TabsTrigger key={value} value={value} className="px-2.5">
                {text}
              </TabsTrigger>
            ))}
            {released && canOperate && !campaign.data_deleted_at && (
              <TabsTrigger value="registrations" className="px-2.5">
                Registrations
              </TabsTrigger>
            )}
          </TabsList>
        </div>
        <TabsContent value="overview" className="space-y-4">
          {form ? (
            <TextEditor
              keys={["campaign_name", "campaign_angle", "value_proposition", "campaign_objective"]}
              form={form}
              onChange={edit}
            />
          ) : (
            <Overview campaign={campaign} />
          )}
          <DecisionHistory decisions={campaign.decisions} />
        </TabsContent>
        <TabsContent value="audience" className="space-y-4">
          {form ? (
            <TextEditor keys={["target_audience"]} form={form} onChange={edit} />
          ) : (
            <p className="max-w-prose">{campaign.target_audience}</p>
          )}
          <Audience campaign={campaign} />
        </TabsContent>
        {(["en", "te"] as const).map((language) => (
          <TabsContent key={language} value={language}>
            {form ? (
              <MessageEditor
                language={language}
                value={form.messages[language]}
                onChange={(change) => editMessage(language, change)}
              />
            ) : (
              <MessageView messages={campaign.messages} language={language} link={link} />
            )}
          </TabsContent>
        ))}
        <TabsContent value="follow-up">
          {form ? (
            <FollowUpEditor
              messages={form.messages}
              onChange={(language, followUp) => editMessage(language, { followUp })}
            />
          ) : (
            <FollowUpView messages={campaign.messages} link={link} />
          )}
        </TabsContent>
        <TabsContent value="offers">
          {form ? (
            <OfferEditor campaign={campaign} offers={form.offers} check={check} onChange={(offers) => edit({ offers })} />
          ) : (
            <OfferView offers={campaign.offers} />
          )}
        </TabsContent>
        <TabsContent value="budget">
          <BudgetView budget={campaign.budget} live={check.result} />
        </TabsContent>
        <TabsContent value="rationale">
          <Rationale campaign={campaign} />
        </TabsContent>
        {released && canOperate && !campaign.data_deleted_at && (
          <TabsContent value="registrations">
            <Registrations campaign={campaign} />
          </TabsContent>
        )}
      </Tabs>
      {draft && (
        <SaveBar
          draft={draft}
          check={check}
          saving={save.isPending}
          error={save.error?.message}
          onSave={save.mutate}
          onCancel={() => setDraft(null)}
        />
      )}
    </>
  );
}

function SaveBar({
  draft,
  check,
  saving,
  error,
  onSave,
  onCancel,
}: {
  draft: Draft;
  check: ReturnType<typeof useOfferCheck>;
  saving: boolean;
  error?: string;
  onSave: (update: Schemas["CampaignUpdate"]) => void;
  onCancel: () => void;
}) {
  const update = toUpdate(draft.before, draft.now, draft.version);
  const empty = missing(draft.now);
  // Offers that were not touched do not stand in the way of a corrected text.
  const offers = offersChanged(draft.before, draft.now);
  const refused = offers && !check.checking && !check.result?.valid;
  const problem =
    error ??
    (empty.length ? `Still empty: ${empty.join(", ")}.` : refused ? "The offers break a limit. See “Offer structure”." : null);
  return (
    <div className="sticky bottom-0 z-10 -mx-4 flex flex-wrap items-center justify-between gap-3 border-t bg-card px-4 py-3 md:-mx-8 md:px-8">
      <p role={problem ? "alert" : "status"} className={problem ? "text-sm text-destructive" : "text-sm text-muted-foreground"}>
        {problem ?? (update ? "Changes are not saved yet." : "Editing all tabs at once. Nothing has changed yet.")}
      </p>
      <div className="flex gap-2">
        <Button variant="outline" disabled={saving} onClick={onCancel}>
          {update ? "Discard changes" : "Cancel"}
        </Button>
        <Button
          disabled={!update || saving || empty.length > 0 || (offers && (check.checking || refused))}
          onClick={() => update && onSave(update)}
        >
          {saving ? "Saving…" : "Save changes"}
        </Button>
      </div>
    </div>
  );
}

function TextEditor({
  keys,
  form,
  onChange,
}: {
  keys: TextKey[];
  form: CampaignForm;
  onChange: (change: Partial<CampaignForm>) => void;
}) {
  return (
    <div className="space-y-5 rounded-lg border bg-card p-4">
      {keys.map((key) => {
        const field = {
          id: key,
          value: form.texts[key],
          "aria-invalid": !form.texts[key].trim(),
          onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
            onChange({ texts: { ...form.texts, [key]: e.target.value } }),
        };
        return (
          <FormField key={key} id={key} label={TEXTS[key]}>
            {key === "campaign_name" ? <Input maxLength={200} {...field} /> : <Textarea maxLength={1000} rows={2} {...field} />}
          </FormField>
        );
      })}
    </div>
  );
}

function Overview({ campaign }: { campaign: Campaign }) {
  const languages = [...new Set(campaign.messages.map((m) => m.language))];
  const facts = [
    [TEXTS.campaign_angle, campaign.campaign_angle],
    [TEXTS.value_proposition, campaign.value_proposition],
    [TEXTS.campaign_objective, campaign.campaign_objective],
    ["Offers", campaign.offers.map((o) => o.name).join(", ") || "None"],
    ["Languages", languages.map(label).join(", ")],
  ] as const;
  return (
    <dl className="space-y-4 rounded-lg border bg-card p-4">
      {facts.map(([name, value]) => (
        <div key={name}>
          <dt className="text-xs text-muted-foreground">{name}</dt>
          <dd className="max-w-prose">{value}</dd>
        </div>
      ))}
      <div>
        <dt className="text-xs text-muted-foreground">Research run</dt>
        <dd>
          <Link href={`/dashboard/research/${campaign.run_id}`} className="text-primary hover:underline">
            {campaign.goal}
          </Link>
        </dd>
      </div>
    </dl>
  );
}

function Audience({ campaign }: { campaign: Campaign }) {
  if (!campaign.audience.length) return <EmptyState title="No business is in this group" />;
  return (
    <section className="space-y-3">
      <div>
        <h2 className="font-medium">{campaign.segment_name}</h2>
        <p className="text-muted-foreground">
          {campaign.segment_description} Only firms with proof that they work in the area are included. The AI does not choose them.
        </p>
      </div>
      <div className="rounded-lg border bg-card">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Business</TableHead>
              <TableHead>Location</TableHead>
              <TableHead>Trust</TableHead>
              <TableHead>Fit</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Why it fits</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {campaign.audience.map((b) => (
              <TableRow key={b.business_id} className="align-top">
                <TableCell className="min-w-40 whitespace-normal">
                  <Link href={`/dashboard/businesses/${b.business_id}`} className="font-medium hover:underline">
                    {b.name}
                  </Link>
                  {!b.still_qualifies && (
                    <p className="text-xs text-destructive">No longer meets the requirements. Do not contact it.</p>
                  )}
                </TableCell>
                <TableCell>
                  {b.town}
                  <p className="text-xs text-muted-foreground">{label(b.area_match)}</p>
                </TableCell>
                <TableCell>
                  <Score value={b.evidence_trust_score} name="Trust score" />
                </TableCell>
                <TableCell>
                  <Score value={b.partnership_fit_score} name="Fit score" />
                </TableCell>
                <TableCell>
                  <StatusBadge status={b.verification_status} />
                </TableCell>
                <TableCell className="min-w-64 text-xs whitespace-normal text-muted-foreground">{b.fit_reason}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

function Rationale({ campaign }: { campaign: Campaign }) {
  return (
    <section className="space-y-3 rounded-lg border bg-card p-4">
      <h2 className="font-medium">Why the AI chose this angle and these offers</h2>
      <p className="max-w-prose leading-relaxed whitespace-pre-line">{campaign.rationale}</p>
      <p className="max-w-prose text-xs text-muted-foreground">
        The AI saw the goal, how many businesses are in the group and what the sources state about them as figures. It did not
        see their names. This text describes the first version and does not change when a person edits the campaign.
      </p>
    </section>
  );
}
