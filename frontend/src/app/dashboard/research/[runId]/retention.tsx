"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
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
import { api, type Schemas } from "@/lib/api/client";
import { formatDate } from "@/lib/format";
import { usePermissions } from "@/lib/session";

type Run = Schemas["RunDetail"];

/** An admin closes the research. That sets the day on which its data is deleted. */
export function Retention({ run }: { run: Run }) {
  const { isAdmin } = usePermissions();
  const { review } = run;
  if (review?.deleted_at)
    return (
      <Notice title={`The data of this research was deleted on ${formatDate(review.deleted_at)}`}>
        Sources, businesses and registrations are gone. The figures, the campaigns and the decisions stay.
      </Notice>
    );
  if (review)
    return (
      <Notice title={`The data of this research will be deleted on ${formatDate(review.delete_after)}`}>
        {review.reviewed_by ?? "An admin"} marked it as reviewed on {formatDate(review.reviewed_at)}.
        {isAdmin && <Undo run={run} />}
      </Notice>
    );
  if (!isAdmin || !["completed", "failed", "cancelled"].includes(run.status)) return null;
  return (
    <Notice title="Has everyone finished with this research?">
      Mark it as reviewed. What it collected is then deleted after 30 days.
      <MarkReviewed run={run} />
    </Notice>
  );
}

function Notice({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-1 rounded-lg border bg-card p-4 text-sm">
      <h2 className="font-medium">{title}</h2>
      <div className="flex flex-wrap items-center justify-between gap-3 text-muted-foreground">{children}</div>
    </section>
  );
}

function useReview(run: Run, action: "mark-reviewed" | "undo-review", onDone?: () => void) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => api<Run>(`/runs/${run.id}/${action}`, { method: "POST" }),
    onSuccess: (updated) => {
      queryClient.setQueryData(["run", run.id], updated);
      onDone?.();
    },
  });
}

function Undo({ run }: { run: Run }) {
  const undo = useReview(run, "undo-review", () => toast.success("The data stays"));
  return (
    <>
      <Button variant="outline" size="sm" disabled={undo.isPending} onClick={() => undo.mutate()}>
        Keep the data
      </Button>
      {undo.isError && <p className="w-full text-destructive">{undo.error.message}</p>}
    </>
  );
}

function MarkReviewed({ run }: { run: Run }) {
  const [open, setOpen] = useState(false);
  const mark = useReview(run, "mark-reviewed", () => setOpen(false));
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        mark.reset();
      }}
    >
      <DialogTrigger render={<Button variant="outline" size="sm" />}>Mark as reviewed</DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Mark this research as reviewed?</DialogTitle>
          <DialogDescription>
            In 30 days the app deletes its sources, evidence, businesses that no other research found, and everyone who
            registered through its campaigns, including their leaderboard points. Open registration pages close on that
            day. You can undo this until then.
          </DialogDescription>
        </DialogHeader>
        {mark.isError && (
          <Alert variant="destructive">
            <AlertDescription>{mark.error.message}</AlertDescription>
          </Alert>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button disabled={mark.isPending} onClick={() => mark.mutate()}>
            {mark.isPending ? "Saving…" : "Mark as reviewed"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
