"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { FormField } from "@/components/form-field";
import { EmptyState } from "@/components/query-state";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, type Schemas } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { label } from "@/lib/labels";

type Data = Schemas["CampaignAnalytics"];
type EventType = Schemas["EventCreate"]["event_type"];

const EVENTS: Record<EventType, string> = {
  opened: "Opened the invitation",
  joined: "Joined",
  ignored: "Ignored it",
};

/** Outcomes are typed in by a person, from what a tester told them. The app never makes any up. */
export function Outcomes({ data, canOperate }: { data: Data; canOperate: boolean }) {
  const queryClient = useQueryClient();
  function changed(updated: Data) {
    queryClient.setQueryData(["analytics", data.campaign_id], updated);
    void queryClient.invalidateQueries({ queryKey: ["analytics"], exact: true });
    void queryClient.invalidateQueries({ queryKey: ["recommendations", data.campaign_id] });
  }
  const remove = useMutation({
    mutationFn: (id: string) => api<Data>(`/campaigns/${data.campaign_id}/events/${id}`, { method: "DELETE" }),
    onSuccess: changed,
    onError: (error) => toast.error(error.message),
  });
  const canChange = canOperate && data.can_record;
  return (
    <section className="space-y-3">
      <h2 className="font-medium">Recorded outcomes</h2>
      {canChange && <RecordOutcome data={data} onRecorded={changed} />}
      {data.events.length === 0 ? (
        <EmptyState title="No tester outcome recorded yet">
          {data.can_record
            ? "Show the invitation to people who agree to test it, then record what they did."
            : "Outcomes can be recorded once the campaign has been approved."}
        </EmptyState>
      ) : (
        <div className="rounded-lg border bg-card">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Tester</TableHead>
                <TableHead>Outcome</TableHead>
                <TableHead>Most important offer</TableHead>
                <TableHead>What they said</TableHead>
                <TableHead>Recorded</TableHead>
                {canChange && <TableHead className="sr-only">Remove</TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.events.map((e) => (
                <TableRow key={e.id}>
                  <TableCell className="font-medium">{e.tester_identifier}</TableCell>
                  <TableCell>{EVENTS[e.event_type]}</TableCell>
                  <TableCell>{e.offer_type ? label(e.offer_type) : "–"}</TableCell>
                  <TableCell className="min-w-48 whitespace-normal">{e.comment ?? "–"}</TableCell>
                  <TableCell className="text-muted-foreground">{formatDateTime(e.created_at)}</TableCell>
                  {canChange && (
                    <TableCell className="text-right">
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={remove.isPending}
                        aria-label={`Remove ${label(e.event_type)} for ${e.tester_identifier}`}
                        onClick={() => remove.mutate(e.id)}
                      >
                        Remove
                      </Button>
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  );
}

const EMPTY = { event_type: "opened" as EventType, offer_type: "", comment: "" };

function RecordOutcome({ data, onRecorded }: { data: Data; onRecorded: (updated: Data) => void }) {
  const [tester, setTester] = useState("");
  const [values, setValues] = useState(EMPTY);
  const [agreed, setAgreed] = useState(false);
  const save = useMutation({
    mutationFn: () =>
      api<Data>(`/campaigns/${data.campaign_id}/events`, {
        method: "POST",
        body: {
          tester_identifier: tester,
          event_type: values.event_type,
          tester_consented: agreed,
          offer_type: values.offer_type || null,
          comment: values.comment.trim() || null,
        },
      }),
    onSuccess: (updated) => {
      onRecorded(updated);
      toast.success(`Recorded for ${tester}`);
      setTester("");
      setValues(EMPTY);
      // The next entry may be about someone else, who has to agree too.
      setAgreed(false);
    },
  });
  const set = (change: Partial<typeof EMPTY>) => setValues((v) => ({ ...v, ...change }));
  return (
    <form
      className="space-y-4 rounded-lg border bg-card p-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div className="grid gap-4 sm:grid-cols-3">
        <FormField id="tester" label="Tester" hint="A number such as T01. Never a name.">
          <Input
            id="tester"
            value={tester}
            placeholder="T01"
            autoComplete="off"
            aria-describedby="tester-note"
            onChange={(e) => setTester(e.target.value.trim().toUpperCase())}
          />
        </FormField>
        <FormField id="event_type" label="What they did" hint="Record every step, such as opened and later joined.">
          <NativeSelect
            id="event_type"
            aria-describedby="event_type-note"
            value={values.event_type}
            onChange={(e) => set({ event_type: e.target.value as EventType })}
          >
            {Object.entries(EVENTS).map(([key, text]) => (
              <option key={key} value={key}>
                {text}
              </option>
            ))}
          </NativeSelect>
        </FormField>
        <FormField id="offer_type" label="Most important offer (optional)">
          <NativeSelect id="offer_type" value={values.offer_type} onChange={(e) => set({ offer_type: e.target.value })}>
            <option value="">Not said</option>
            {data.offers.map((o) => (
              <option key={o.offer_type} value={o.offer_type}>
                {o.name}
              </option>
            ))}
          </NativeSelect>
        </FormField>
      </div>
      <FormField id="comment" label="What they said (optional)">
        <Input
          id="comment"
          maxLength={300}
          value={values.comment}
          autoComplete="off"
          onChange={(e) => set({ comment: e.target.value })}
        />
      </FormField>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          className="size-4 accent-primary"
          checked={agreed}
          onChange={(e) => setAgreed(e.target.checked)}
        />
        This person really tested the invitation and agreed that we record the outcome.
      </label>
      {save.isError && (
        <Alert variant="destructive">
          <AlertDescription>{save.error.message}</AlertDescription>
        </Alert>
      )}
      <Button type="submit" disabled={save.isPending || !agreed || !/^T\d{2,4}$/.test(tester)}>
        Record outcome
      </Button>
    </form>
  );
}
