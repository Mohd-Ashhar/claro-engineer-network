"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { CopyButton } from "@/components/copy-button";
import { Pagination } from "@/components/pagination";
import { EmptyState, QueryState } from "@/components/query-state";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, apiPage, type Schemas } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { label } from "@/lib/labels";
import { usePermissions } from "@/lib/session";

type Campaign = Schemas["CampaignDetail"];

export function RegistrationLink({
  campaign,
  onChanged,
}: {
  campaign: Campaign;
  onChanged: (updated: Campaign) => void;
}) {
  const { canOperate } = usePermissions();
  const change = useMutation({
    mutationFn: (action: "pause" | "reopen") => api<Campaign>(`/campaigns/${campaign.id}/${action}`, { method: "POST" }),
    onSuccess: onChanged,
    onError: (error) => toast.error(error.message),
  });
  if (campaign.status === "paused")
    return (
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-card p-4 text-sm">
        <div>
          <h2 className="font-medium">The registration page is closed</h2>
          <p className="text-muted-foreground">The link does not work at the moment. The approval still stands.</p>
        </div>
        {canOperate && (
          <Button size="sm" disabled={change.isPending} onClick={() => change.mutate("reopen")}>
            Open it again
          </Button>
        )}
      </section>
    );
  if (campaign.status !== "approved") return null;
  const link = campaign.registration_link;
  if (!link)
    return (
      <p role="status" className="rounded-lg border bg-card px-4 py-3 text-sm">
        The registration page is being opened. This takes a few seconds.
      </p>
    );
  return (
    <section className="space-y-3 rounded-lg border bg-card p-4 text-sm">
      <div>
        <h2 className="font-medium">The registration page is open</h2>
        <p className="text-muted-foreground">
          Since {formatDateTime(link.activated_at)}. {link.registrations}{" "}
          {link.registrations === 1 ? "person has" : "people have"} registered. Share the link only with the businesses of
          this campaign. The app does not send it.
        </p>
        <p className="text-muted-foreground">
          If somebody replies STOP, do not write to them again, and record the answer as “Ignored it” under Analytics.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <code className="min-w-0 rounded-md bg-muted px-2 py-1 text-xs break-all">{link.url}</code>
        <CopyButton text={link.url}>Copy link</CopyButton>
        <a href={link.url} target="_blank" rel="noreferrer" className={buttonVariants({ variant: "outline", size: "sm" })}>
          Open page
        </a>
        {canOperate && (
          <Button variant="outline" size="sm" disabled={change.isPending} onClick={() => change.mutate("pause")}>
            Close registration
          </Button>
        )}
      </div>
    </section>
  );
}

/** Personal details, for the people who run the campaign. The API refuses them to other roles. */
export function Registrations({ campaign }: { campaign: Campaign }) {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["registrations", campaign.id, page],
    queryFn: () => apiPage<Schemas["RegistrationListItem"][]>(`/campaigns/${campaign.id}/registrations?page=${page}`),
    refetchInterval: 15_000,
  });
  return (
    <QueryState query={query}>
      {({ data, meta }) =>
        data.length === 0 ? (
          <EmptyState title="Nobody has registered yet" />
        ) : (
          <div className="space-y-4">
            <p className="text-muted-foreground">These are personal details. Do not copy them into other systems.</p>
            <div className="rounded-lg border bg-card">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Name</TableHead>
                    <TableHead>Business</TableHead>
                    <TableHead>District</TableHead>
                    <TableHead>Experience</TableHead>
                    <TableHead>Services</TableHead>
                    <TableHead className="text-right">Points</TableHead>
                    <TableHead>Registered</TableHead>
                    <TableHead>
                      <span className="sr-only">Delete</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.map((r) => (
                    <TableRow key={r.id}>
                      <TableCell>
                        <p className="font-medium">{r.full_name}</p>
                        <p className="text-xs text-muted-foreground">Leaderboard: {r.display_name}</p>
                      </TableCell>
                      <TableCell>
                        {r.business_name ?? "–"}
                        <p className="text-xs text-muted-foreground">{label(r.member_type)}</p>
                      </TableCell>
                      <TableCell>{r.district}</TableCell>
                      <TableCell>
                        {r.years_experience} {r.years_experience === 1 ? "year" : "years"}
                        <p className="text-xs text-muted-foreground">{r.solar_experience ? "With solar" : "Not in solar"}</p>
                      </TableCell>
                      <TableCell className="min-w-40 whitespace-normal">{r.services.map(label).join(", ") || "–"}</TableCell>
                      <TableCell className="text-right tabular-nums">{r.points}</TableCell>
                      <TableCell className="text-muted-foreground">
                        {formatDateTime(r.registered_at)}
                        <p className="text-xs">Agreed to notice {r.consent_version}</p>
                      </TableCell>
                      <TableCell>
                        <DeleteRegistration
                          campaignId={campaign.id}
                          registration={r}
                          // The last person on a page takes the page with them.
                          onDeleted={() => data.length === 1 && setPage(Math.max(1, page - 1))}
                        />
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            <Pagination meta={meta} onPage={setPage} />
          </div>
        )
      }
    </QueryState>
  );
}

/** For someone who asks to be removed. Nothing of the registration is kept. */
function DeleteRegistration({
  campaignId,
  registration,
  onDeleted,
}: {
  campaignId: string;
  registration: Schemas["RegistrationListItem"];
  onDeleted: () => void;
}) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const remove = useMutation({
    mutationFn: () => api(`/campaigns/${campaignId}/registrations/${registration.id}`, { method: "DELETE" }),
    onSuccess: () => {
      setOpen(false);
      onDeleted();
      toast.success("Registration deleted");
      for (const key of ["registrations", "campaign", "analytics", "leaderboard", "dashboard"])
        void queryClient.invalidateQueries({ queryKey: [key] });
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        remove.reset();
      }}
    >
      <DialogTrigger
        render={<Button variant="ghost" size="icon" aria-label={`Delete the registration of ${registration.full_name}`} />}
      >
        <Trash2 />
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Delete this registration?</DialogTitle>
          <DialogDescription>
            {registration.full_name} disappears from this list and from the leaderboard, with all points. This cannot be
            undone.
          </DialogDescription>
        </DialogHeader>
        {remove.isError && (
          <Alert variant="destructive">
            <AlertDescription>{remove.error.message}</AlertDescription>
          </Alert>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button variant="destructive" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {remove.isPending ? "Deleting…" : "Delete registration"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
