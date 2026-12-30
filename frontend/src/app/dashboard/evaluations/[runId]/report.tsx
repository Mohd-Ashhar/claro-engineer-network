"use client";

import { useQuery } from "@tanstack/react-query";
import { QueryState } from "@/components/query-state";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, type Schemas } from "@/lib/api/client";
import { formatDate, formatUsd } from "@/lib/format";
import { label } from "@/lib/labels";
import { CATEGORIES } from "./questions";

type Measure = Schemas["Measure"];

/** Every figure is worked out by the server from the stored answers. */
export function Report({ evaluation }: { evaluation: Schemas["EvaluationDetail"] }) {
  const query = useQuery({
    queryKey: ["evaluation-report", evaluation.run_id],
    queryFn: () => api<Schemas["EvaluationReport"]>(`/evaluations/${evaluation.run_id}/report`),
  });
  return (
    <QueryState query={query}>
      {(report) => (
        <section className="space-y-5 rounded-lg border bg-card p-4">
          <div>
            <h2 className="text-lg font-semibold">
              {report.correct} of {report.correct + report.incorrect} judged cases correct
              {report.accuracy !== null && ` (${report.accuracy}%)`}
            </h2>
            <p className="text-sm text-muted-foreground">
              {report.cases} cases, assessed by {report.evaluators} {report.evaluators === 1 ? "person" : "people"} until{" "}
              {formatDate(report.finished_at)}
              {report.not_judged > 0 && `. ${report.not_judged} could not be judged`}.
            </p>
          </div>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>What the AI did</TableHead>
                <TableHead className="text-right">Correct</TableHead>
                <TableHead className="text-right">Incorrect</TableHead>
                <TableHead className="text-right">Accuracy</TableHead>
                <TableHead>Details</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {report.categories.map((c) => (
                <TableRow key={c.category} className="align-top">
                  <TableCell className="font-medium">
                    {CATEGORIES.find((x) => x.key === c.category)?.name}
                    {c.not_judged > 0 && (
                      <p className="text-xs font-normal text-muted-foreground">{c.not_judged} not judged</p>
                    )}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{c.correct}</TableCell>
                  <TableCell className="text-right tabular-nums">{c.incorrect}</TableCell>
                  <TableCell className="text-right tabular-nums">{c.accuracy === null ? "–" : `${c.accuracy}%`}</TableCell>
                  <TableCell className="min-w-64 whitespace-normal">
                    <ul className="space-y-0.5 text-muted-foreground">
                      {c.measures.map((m) => (
                        <li key={m.key}>
                          {label(m.key)}: <span className="tabular-nums">{measureText(m)}</span>
                        </li>
                      ))}
                    </ul>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <dl className="grid gap-3 text-sm sm:grid-cols-3">
            <Cost
              name={`AI and search cost for each verified lead (${report.businesses_verified})`}
              value={report.cost_per_verified_lead}
            />
            <Cost
              name={`The same with partially verified leads (${report.businesses_usable})`}
              value={report.cost_per_usable_lead}
            />
            <Cost name="AI cost for each business checked" value={report.ai_cost_per_checked_business} />
            <Cost name="Search cost for each business checked" value={report.search_cost_per_checked_business} />
            <Cost name="AI cost of all research so far" value={report.total_ai_cost} />
          </dl>
          <div className="space-y-1 text-sm">
            <h3 className="font-medium">Limitations</h3>
            <ul className="max-w-prose list-disc space-y-0.5 pl-5 text-muted-foreground">
              {report.limitations.map((text) => (
                <li key={text}>{text}</li>
              ))}
            </ul>
          </div>
        </section>
      )}
    </QueryState>
  );
}

function Cost({ name, value }: { name: string; value: string | null }) {
  return (
    <div className="flex flex-col-reverse justify-end rounded-md border px-3 py-2">
      <dt className="text-xs text-muted-foreground">{name}</dt>
      <dd className="text-lg font-semibold tabular-nums">{value === null ? "–" : formatUsd(value)}</dd>
    </div>
  );
}

export function measureText({ value, unit }: Measure) {
  if (value === null) return "cannot be measured with these cases";
  const number = Number(value);
  return { percent: `${number}%`, count: String(number), points: `${number} points`, rating: `${number} of 5` }[unit];
}
