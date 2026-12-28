"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Pagination } from "@/components/pagination";
import { EmptyState, QueryState } from "@/components/query-state";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiPage, type Schemas } from "@/lib/api/client";
import { formatDate } from "@/lib/format";
import { label } from "@/lib/labels";

const RESULTS: Record<string, string> = {
  pending: "Not read yet",
  extracted: "Business found",
  no_business: "No business in the area",
  failed: "Could not be read",
  blocked: "Site does not allow reading",
};

export function RunSources({ runId, moving }: { runId: string; moving: boolean }) {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["run-sources", runId, page],
    queryFn: () => apiPage<Schemas["Source"][]>(`/runs/${runId}/sources?page=${page}&limit=25`),
    placeholderData: keepPreviousData,
    refetchInterval: moving ? 4_000 : false,
  });
  return (
    <QueryState query={query}>
      {({ data, meta }) =>
        data.length === 0 ? (
          <EmptyState title="No sources yet" />
        ) : (
          <div className="space-y-4">
            <div className="rounded-lg border bg-card">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Source</TableHead>
                    <TableHead>Kind</TableHead>
                    <TableHead>Result</TableHead>
                    <TableHead>Dated</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.map((source) => (
                    <TableRow key={source.id} className="align-top">
                      <TableCell className="max-w-sm min-w-56 whitespace-normal">
                        <a
                          href={source.source_url}
                          target="_blank"
                          rel="noopener noreferrer nofollow"
                          className="font-medium break-words hover:underline"
                        >
                          {source.title}
                        </a>
                        <p className="text-xs text-muted-foreground">{source.source_name}</p>
                      </TableCell>
                      <TableCell>
                        {label(source.source_type)}
                        <p className="text-xs text-muted-foreground">
                          {source.access_mode === "fetched" ? "Page read" : "Search summary only"}
                        </p>
                      </TableCell>
                      <TableCell className="min-w-44 whitespace-normal">
                        {RESULTS[source.extraction_status] ?? label(source.extraction_status)}
                        {source.note && <p className="text-xs text-muted-foreground">{source.note}</p>}
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {source.published_at ? formatDate(source.published_at) : "No date"}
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
