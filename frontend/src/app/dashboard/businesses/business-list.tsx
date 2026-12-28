"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useRef } from "react";
import { FormField } from "@/components/form-field";
import { Pagination } from "@/components/pagination";
import { EmptyState, QueryState } from "@/components/query-state";
import { Score } from "@/components/score";
import { StatusBadge } from "@/components/status-badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiPage, type Schemas } from "@/lib/api/client";
import { formatDate } from "@/lib/format";
import { label } from "@/lib/labels";

type Business = Schemas["BusinessListItem"];

const FILTERS = [
  { key: "district", name: "District", options: ["Warangal", "Hanamkonda"].map((d) => [d, d]) },
  { key: "area_match", name: "Location", options: ["based_in", "serves"].map((v) => [v, label(v)]) },
  {
    key: "verification_status",
    name: "Status",
    options: ["verified", "partially_verified", "needs_review", "insufficient_evidence", "unverified"].map((v) => [
      v,
      label(v),
    ]),
  },
  { key: "min_trust_score", name: "Trust score", options: ["75", "55"].map((v) => [v, `${v} or more`]) },
  { key: "min_fit_score", name: "Fit score", options: ["75", "50"].map((v) => [v, `${v} or more`]) },
] as const;
const SORTS = [
  ["trust_score", "Trust score"],
  ["fit_score", "Fit score"],
  ["sources", "Most sources"],
  ["name", "Name"],
  ["newest", "Newest"],
] as const;
const KNOWN = new Set<string>([...FILTERS.map((f) => f.key), "search", "run_id"]);

/** The filters live in the address, so returning from a business shows the same list. */
export function BusinessList() {
  const params = useSearchParams();
  const typing = useRef<ReturnType<typeof setTimeout>>(undefined);
  const query = useQuery({
    queryKey: ["businesses", params.toString()],
    queryFn: () => apiPage<Business[]>(`/businesses?${params}`),
    placeholderData: keepPreviousData,
  });

  function change(key: string, value: string) {
    // Read the address again: typing may have changed it since this was drawn.
    const next = new URLSearchParams(window.location.search);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "page") next.delete("page");
    window.history.replaceState(null, "", `?${next}`);
  }

  const filtered = [...params.keys()].some((key) => KNOWN.has(key));
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-7">
        <FormField id="search" label="Name">
          <Input
            // Drawn again after "Clear filters", which empties it.
            key={filtered ? "filled" : "empty"}
            id="search"
            type="search"
            placeholder="Search"
            maxLength={100}
            defaultValue={params.get("search") ?? ""}
            onChange={(e) => {
              const text = e.target.value.trim();
              clearTimeout(typing.current);
              typing.current = setTimeout(() => change("search", text), 300);
            }}
          />
        </FormField>
        {FILTERS.map(({ key, name, options }) => (
          <FormField key={key} id={key} label={name}>
            <NativeSelect id={key} value={params.get(key) ?? ""} onChange={(e) => change(key, e.target.value)}>
              <option value="">All</option>
              {options.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </NativeSelect>
          </FormField>
        ))}
        <FormField id="sort" label="Sort by">
          <NativeSelect id="sort" value={params.get("sort") ?? "trust_score"} onChange={(e) => change("sort", e.target.value)}>
            {SORTS.map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </NativeSelect>
        </FormField>
      </div>
      {filtered && (
        <div className="flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
          {params.get("run_id") && <span>Showing one research run.</span>}
          <Button variant="outline" size="sm" onClick={() => window.history.replaceState(null, "", "?")}>
            Clear filters
          </Button>
        </div>
      )}
      <QueryState query={query} rows={8}>
        {({ data, meta }) =>
          data.length === 0 ? (
            <EmptyState title={filtered ? "No business matches these filters" : "No businesses yet"}>
              {!filtered && "Businesses appear here once a research run has read its sources."}
            </EmptyState>
          ) : (
            <div className="space-y-4">
              <p className="text-sm text-muted-foreground tabular-nums" role="status">
                {meta?.total} {meta?.total === 1 ? "business" : "businesses"}
              </p>
              <BusinessTable businesses={data} />
              <Pagination meta={meta} onPage={(page) => change("page", String(page))} />
            </div>
          )
        }
      </QueryState>
    </div>
  );
}

function BusinessTable({ businesses }: { businesses: Business[] }) {
  return (
    <div className="rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Business</TableHead>
            <TableHead>Location</TableHead>
            <TableHead>Trust</TableHead>
            <TableHead>Fit</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="text-right">Sources</TableHead>
            <TableHead>Last verified</TableHead>
            <TableHead>
              <span className="sr-only">Actions</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {businesses.map((b) => (
            <TableRow key={b.id}>
              <TableCell className="min-w-48 whitespace-normal">
                <Link href={`/dashboard/businesses/${b.id}`} className="font-medium hover:underline">
                  {b.name}
                </Link>
                <p className="text-xs text-muted-foreground">
                  {label(b.business_type)}
                  {b.possible_duplicate && " · possible duplicate"}
                </p>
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
              <TableCell className="text-right tabular-nums">{b.sources}</TableCell>
              <TableCell className="text-muted-foreground">{formatDate(b.last_verified_at)}</TableCell>
              <TableCell>
                <Link
                  href={`/dashboard/businesses/${b.id}`}
                  aria-label={`Evidence for ${b.name}`}
                  className={buttonVariants({ variant: "outline", size: "sm" })}
                >
                  Evidence
                </Link>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
