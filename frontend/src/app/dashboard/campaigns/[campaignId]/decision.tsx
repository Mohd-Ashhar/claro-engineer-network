"use client";

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { FormField } from "@/components/form-field";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { api, type Schemas } from "@/lib/api/client";
import { formatDateTime, formatRupees } from "@/lib/format";

type Campaign = Schemas["CampaignDetail"];
type Action = "approve" | "request-revision" | "reject";

const ACTIONS: Record<Action, { button: string; title: string; confirm: string; done: string }> = {
  "request-revision": {
    button: "Request changes",
    title: "What has to change?",
    confirm: "Send back",
    done: "Sent back with your comment",
  },
  reject: { button: "Reject", title: "Reject this campaign?", confirm: "Reject campaign", done: "Campaign rejected" },
  approve: {
    button: "Approve",
    title: "Approve this campaign?",
    confirm: "Approve campaign",
    done: "Approved. The registration page is being opened.",
  },
};

/** Every decision is confirmed in a dialog, and is about the version on the screen. */
export function DecisionButtons({ campaign, onDecided }: { campaign: Campaign; onDecided: (updated: Campaign) => void }) {
  return (
    <>
      <DecisionDialog action="request-revision" campaign={campaign} onDecided={onDecided} />
      <DecisionDialog action="reject" campaign={campaign} onDecided={onDecided} />
      <DecisionDialog action="approve" campaign={campaign} onDecided={onDecided} />
    </>
  );
}

function DecisionDialog({
  action,
  campaign,
  onDecided,
}: {
  action: Action;
  campaign: Campaign;
  onDecided: (updated: Campaign) => void;
}) {
  const [open, setOpen] = useState(false);
  const [comments, setComments] = useState("");
  const text = ACTIONS[action];
  const approving = action === "approve";
  const decide = useMutation({
    mutationFn: () =>
      api<Campaign>(`/campaigns/${campaign.id}/${action}`, {
        method: "POST",
        body: { version: campaign.version, comments: comments.trim() || null },
      }),
    onSuccess: (updated) => {
      setOpen(false);
      onDecided(updated);
      toast.success(text.done);
    },
  });
  const field = `${action}-comment`;
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        decide.reset();
      }}
    >
      <DialogTrigger
        render={<Button variant={approving ? "default" : "outline"} disabled={approving && campaign.open_problems > 0} />}
      >
        {text.button}
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{text.title}</DialogTitle>
          <DialogDescription>
            {approving
              ? "This opens the registration page. No message is sent: you share the texts and the link yourself. Texts and offers cannot change afterwards."
              : action === "reject"
                ? "A rejected campaign cannot be used or changed any more. To have it improved, request changes instead."
                : "The campaign goes back to the operations manager, who changes it and submits it again."}
          </DialogDescription>
        </DialogHeader>
        {approving && <WhatIsApproved campaign={campaign} />}
        <FormField id={field} label={approving ? "Comment (optional)" : "Reason"}>
          <Textarea id={field} rows={3} maxLength={1000} value={comments} onChange={(e) => setComments(e.target.value)} />
        </FormField>
        {decide.isError && (
          <Alert variant="destructive">
            <AlertDescription>{decide.error.message}</AlertDescription>
          </Alert>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button
            variant={action === "reject" ? "destructive" : "default"}
            disabled={decide.isPending || (!approving && comments.trim().length < 3)}
            onClick={() => decide.mutate()}
          >
            {decide.isPending ? "Saving…" : text.confirm}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function WhatIsApproved({ campaign }: { campaign: Campaign }) {
  const facts = [
    ["Campaign", campaign.campaign_name],
    ["Addressed to", `${campaign.audience_size} ${campaign.audience_size === 1 ? "business" : "businesses"}`],
    ["Offers", campaign.offers.map((o) => o.name).join(", ")],
    ["Budget it commits", formatRupees(campaign.budget.required)],
    ["Left of the total afterwards", formatRupees(campaign.budget.remaining_after)],
  ];
  return (
    <dl className="divide-y rounded-md border">
      {facts.map(([name, value]) => (
        <div key={name} className="flex justify-between gap-4 px-3 py-2">
          <dt className="text-muted-foreground">{name}</dt>
          <dd className="text-right font-medium">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const DECIDED: Record<Schemas["Decision"]["action"], string> = {
  approved: "Approved",
  rejected: "Rejected",
  requested_revision: "Changes requested",
};

/** The reason a campaign came back or was turned down, where the operator sees it first. */
export function ReasonGiven({ campaign }: { campaign: Campaign }) {
  const [latest] = campaign.decisions;
  if (!latest?.comments || !["needs_revision", "rejected"].includes(campaign.status)) return null;
  return (
    <Alert>
      <AlertDescription>
        <p className="font-medium text-foreground">
          {DECIDED[latest.action]} by {latest.reviewer}
        </p>
        <p className="whitespace-pre-line">{latest.comments}</p>
      </AlertDescription>
    </Alert>
  );
}

export function DecisionHistory({ decisions }: { decisions: Campaign["decisions"] }) {
  if (!decisions.length) return null;
  return (
    <section className="rounded-lg border bg-card">
      <h2 className="border-b px-4 py-3 text-sm font-medium">Decisions</h2>
      <ol className="divide-y">
        {decisions.map((d) => (
          <li key={d.created_at} className="space-y-1 px-4 py-3">
            <p className="flex flex-wrap items-baseline justify-between gap-x-4">
              <span className="font-medium">{DECIDED[d.action]}</span>
              <span className="text-xs text-muted-foreground">
                {d.reviewer}, version {d.campaign_version}, {formatDateTime(d.created_at)}
              </span>
            </p>
            {d.comments && <p className="max-w-prose whitespace-pre-line text-muted-foreground">{d.comments}</p>}
          </li>
        ))}
      </ol>
    </section>
  );
}
