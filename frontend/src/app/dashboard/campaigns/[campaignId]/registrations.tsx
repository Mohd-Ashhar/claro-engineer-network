"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { CopyButton } from "@/components/copy-button";
import { Pagination } from "@/components/pagination";
import { EmptyState, QueryState } from "@/components/query-state";
import { buttonVariants } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiPage, type Schemas } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { label } from "@/lib/labels";

type Campaign = Schemas["CampaignDetail"];

export function RegistrationLink({ campaign }: { campaign: Campaign }) {
  if (campaign.status !== "approved") return null;
  const link = campaign.registration_link;
  if (!link)
    return (
      <p role="status" className="rounded-lg border bg-card px-4 py-3">
        The registration page is being opened. This takes a few seconds.
      </p>
    );
  return (
    <section className="space-y-3 rounded-lg border bg-card p-4">
      <div>
        <h2 className="font-medium">The registration page is open</h2>
        <p className="text-muted-foreground">
          Since {formatDateTime(link.activated_at)}. {link.registrations}{" "}
          {link.registrations === 1 ? "person has" : "people have"} registered. Share the link only with the businesses of
          this campaign. The app does not send it.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <code className="min-w-0 rounded-md bg-muted px-2 py-1 text-xs break-all">{link.url}</code>
        <CopyButton text={link.url}>Copy link</CopyButton>
        <a href={link.url} target="_blank" rel="noreferrer" className={buttonVariants({ variant: "outline", size: "sm" })}>
          Open page
        </a>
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
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.map((r) => (
                    <TableRow key={r.id} className="align-top">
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
