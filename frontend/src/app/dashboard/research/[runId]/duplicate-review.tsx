"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { api, type Schemas } from "@/lib/api/client";

type Pair = Schemas["DuplicatePair"];

const REASONS: Record<string, string> = {
  same_name_only: "The names match, but nothing else confirms it.",
  same_domain_only: "They share a website, but the names differ.",
  same_registration_different_name: "They share a registration number, but the names differ.",
  different_registrations: "They look alike, but have different registration numbers.",
};

/** Pairs the system was not sure enough to join. */
export function DuplicateReview({ runId, count }: { runId: string; count: number }) {
  const queryClient = useQueryClient();
  const query = useQuery({
    // The count changes when the run or another person settles a pair.
    queryKey: ["duplicates", runId, count],
    queryFn: () => api<Pair[]>(`/runs/${runId}/duplicates`),
  });
  const decide = useMutation({
    mutationFn: ({ id, same }: { id: string; same: boolean }) =>
      api(`/duplicates/${id}/resolve`, { method: "POST", body: { same_business: same } }),
    onSuccess: (_, { same }) => toast.success(same ? "Joined into one business" : "Kept as two businesses"),
    onError: (error) => toast.error(error.message),
    onSettled: () =>
      Promise.all(
        [["duplicates", runId], ["run", runId], ["businesses"], ["business"], ["evidence"]].map((queryKey) =>
          queryClient.invalidateQueries({ queryKey }),
        ),
      ),
  });
  if (!query.data?.length) return null;
  return (
    <section id="duplicates" className="scroll-mt-6 rounded-lg border bg-card">
      <div className="border-b px-4 py-3">
        <h2 className="text-sm font-medium">Same business or two? ({query.data.length})</h2>
        <p className="text-sm text-muted-foreground">Records are only joined automatically when two separate facts agree.</p>
      </div>
      <ul className="max-h-[32rem] divide-y overflow-y-auto">
        {query.data.map((pair) => (
          <li key={pair.id} className="space-y-3 px-4 py-3 text-sm">
            <p className="text-muted-foreground">{REASONS[pair.rule] ?? "They may be the same."}</p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Side side={pair.left} />
              <Side side={pair.right} />
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={decide.isPending}
                onClick={() => decide.mutate({ id: pair.id, same: true })}
              >
                Same business
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={decide.isPending}
                onClick={() => decide.mutate({ id: pair.id, same: false })}
              >
                Two businesses
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Side({ side }: { side: Schemas["DuplicateSide"] }) {
  return (
    <div className="min-w-0">
      <Link href={`/dashboard/businesses/${side.id}`} className="font-medium hover:underline">
        {side.name}
      </Link>
      <p className="text-xs text-muted-foreground">
        {side.town}
        {side.website_url && ` · ${new URL(side.website_url).hostname}`}
      </p>
      <p className="text-xs break-words text-muted-foreground">From {side.source_names.join(", ")}</p>
    </div>
  );
}
