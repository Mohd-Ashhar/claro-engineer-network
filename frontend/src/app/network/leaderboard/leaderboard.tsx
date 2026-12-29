"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { FormField } from "@/components/form-field";
import { EmptyState, QueryState } from "@/components/query-state";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, type Schemas } from "@/lib/api/client";

// The districts the network covers. The API refuses others.
const DISTRICTS = ["Warangal", "Hanamkonda"];

/** Public. The API sends only what members agreed to show. */
export function Leaderboard() {
  const [district, setDistrict] = useState("");
  const query = useQuery({
    queryKey: ["leaderboard", district],
    queryFn: () =>
      api<Schemas["LeaderboardRow"][]>(`/leaderboard${district && `?district=${district}`}`, { anonymous: true }),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  });
  return (
    <main className="mx-auto w-full max-w-2xl flex-1 space-y-6 px-4 py-6 sm:py-10">
      <header className="space-y-1">
        <p className="font-semibold text-primary">Claro Energy</p>
        <h1 className="text-2xl font-semibold tracking-tight">Partner leaderboard</h1>
        <p className="text-muted-foreground">
          Members earn points for joining, for solar experience and for offering more than one service. Members choose the
          name shown here.
        </p>
      </header>
      <div className="w-52">
        <FormField id="district" label="District">
          <NativeSelect id="district" value={district} onChange={(e) => setDistrict(e.target.value)}>
            <option value="">All</option>
            {DISTRICTS.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </NativeSelect>
        </FormField>
      </div>
      <QueryState query={query}>
        {(rows) =>
          rows.length === 0 ? (
            <EmptyState title={district ? `No members in ${district} yet` : "No members yet"} />
          ) : (
            <>
              <div className="rounded-lg border bg-card">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="w-16">Rank</TableHead>
                      <TableHead>Member</TableHead>
                      <TableHead className="text-right">Points</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {rows.map((row, index) => (
                      // Names can repeat, so the place in the list is part of the key.
                      <TableRow key={`${index}-${row.display_name}`} className="align-top">
                        <TableCell className="text-lg font-semibold tabular-nums">{row.rank}</TableCell>
                        <TableCell className="whitespace-normal">
                          <p className="font-medium break-words">{row.display_name}</p>
                          <p className="text-muted-foreground">
                            {row.district}, {row.state}
                          </p>
                          {row.benefits.length > 0 && (
                            <p className="text-xs text-muted-foreground">Offers: {row.benefits.join(", ")}</p>
                          )}
                        </TableCell>
                        <TableCell className="text-right text-lg font-semibold tabular-nums">{row.points}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              <p className="text-xs text-muted-foreground">
                Offers apply once Claro has confirmed the registration. Members with equal points share a rank.
              </p>
            </>
          )
        }
      </QueryState>
    </main>
  );
}
