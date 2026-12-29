"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { FormField } from "@/components/form-field";
import { DIMENSIONS } from "@/components/score-breakdown";
import { StatusBadge } from "@/components/status-badge";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { api, type Schemas } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { label } from "@/lib/labels";
import { cn } from "@/lib/utils";
import { CaseContent } from "./case-content";
import {
  CATEGORIES,
  type Case,
  type Chosen,
  fromAnswers,
  type Question,
  questionsFor,
  toAnswers,
  totalPoints,
} from "./questions";

type Guide = Schemas["TrustGuide"];

export function CaseForm({
  runId,
  item,
  number,
  guide,
  onNext,
}: {
  runId: string;
  item: Case;
  number: number;
  guide: Guide;
  onNext: () => void;
}) {
  const queryClient = useQueryClient();
  const [chosen, setChosen] = useState<Chosen>(() => fromAnswers(item.result?.answers));
  const [notes, setNotes] = useState(item.result?.notes ?? "");
  const category = CATEGORIES.find((c) => c.key === item.category)!;
  // The AI's answer appears after these, so the person stays on the case to read it.
  const blind = item.category === "trust_scoring" || item.category === "deduplication";
  const save = useMutation({
    mutationFn: (answers: Schemas["Assess"]["answers"]) =>
      api<Schemas["EvaluationDetail"]>(`/evaluations/${runId}/cases/${item.id}`, {
        method: "PUT",
        body: { answers, notes: notes.trim() || null },
      }),
    onSuccess: (updated, answers) => {
      queryClient.setQueryData(["evaluation", runId], updated);
      for (const key of ["evaluations", "evaluation-report"]) void queryClient.invalidateQueries({ queryKey: [key] });
      toast.success("Saved");
      if (!blind || !answers) onNext();
    },
  });
  const set = (key: string, value: string) => setChosen((c) => ({ ...c, [key]: value }));
  const { content } = item;
  const answers = content && toAnswers(content, chosen, guide);

  return (
    <article className="space-y-5 rounded-lg border bg-card p-4">
      <header className="space-y-1">
        <h2 className="font-medium">
          {category.name}, case {number}
        </h2>
        <p className="max-w-prose text-sm text-muted-foreground">{category.task}</p>
      </header>
      {content && <CaseContent content={content} />}
      {item.withheld && <AiAnswer answer={item.withheld} />}
      {item.result && <Given item={item} />}
      {content && !item.final && (
        <form
          className="space-y-5 border-t pt-5"
          onSubmit={(e) => {
            e.preventDefault();
            if (answers) save.mutate(answers);
          }}
        >
          {content.category === "trust_scoring" ? (
            <TrustQuestions guide={guide} chosen={chosen} onChoose={set} />
          ) : (
            questionsFor(content).map((q) => (
              <Choice key={q.key} question={q} value={chosen[q.key]} onChoose={(value) => set(q.key, value)} />
            ))
          )}
          <FormField
            id="notes"
            label="Notes"
            hint="Optional, but needed if you cannot judge the case. No phone numbers or email addresses."
          >
            <Textarea id="notes" rows={2} maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </FormField>
          {save.isError && (
            <Alert variant="destructive">
              <AlertDescription>{save.error.message}</AlertDescription>
            </Alert>
          )}
          {blind && <p className="text-sm text-muted-foreground">You cannot change this answer after saving it.</p>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={!answers || save.isPending}>
              {save.isPending ? "Saving…" : blind ? "Save and compare with the AI" : "Save and continue"}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={!notes.trim() || save.isPending}
              onClick={() => save.mutate(null)}
            >
              I cannot judge this
            </Button>
          </div>
        </form>
      )}
      {(item.final || !content) && <Button onClick={onNext}>Continue</Button>}
    </article>
  );
}

/** A group of large radio buttons, usable with a finger and with the keyboard. */
function Choice({
  question,
  value,
  onChoose,
}: {
  question: Question;
  value: string | undefined;
  onChoose: (value: string) => void;
}) {
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">{question.text}</legend>
      <div className="flex flex-wrap gap-2">
        {question.options.map(([option, text]) => (
          <label
            key={option}
            className={cn(
              "flex cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm has-focus-visible:ring-2 has-focus-visible:ring-ring",
              value === option && "border-primary bg-accent",
            )}
          >
            <input
              type="radio"
              name={question.key}
              value={option}
              checked={value === option}
              onChange={() => onChoose(option)}
              className="accent-primary"
            />
            {text}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

const STATUSES = ["verified", "partially_verified", "needs_review", "insufficient_evidence"];

/** The person places the evidence in the same bands as the scoring rules. The points add up by themselves. */
function TrustQuestions({
  guide,
  chosen,
  onChoose,
}: {
  guide: Guide;
  chosen: Chosen;
  onChoose: (key: string, value: string) => void;
}) {
  const total = totalPoints(chosen, guide);
  return (
    <>
      {guide.lines.map((line) => (
        <Choice
          key={line.dimension}
          question={{
            key: line.dimension,
            text: DIMENSIONS[line.dimension] ?? line.dimension,
            options: line.bands.map((b) => [String(b.points), `${b.meaning} (${b.points})`]),
          }}
          value={chosen[line.dimension]}
          onChoose={(value) => onChoose(line.dimension, value)}
        />
      ))}
      <p className="text-sm">
        Your score: <strong className="tabular-nums">{total ?? "–"}</strong> of 100
      </p>
      <Choice
        question={{ key: "status", text: "Your status", options: STATUSES.map((s) => [s, label(s)]) }}
        value={chosen.status}
        onChoose={(value) => onChoose("status", value)}
      />
      <p className="max-w-prose text-xs text-muted-foreground">
        Verified: {guide.verified_from} points or more, with an official source or the business&apos;s own website. Partially
        verified: {guide.partially_verified_from} points or more. Needs review: something important does not add up.
        Insufficient evidence: fewer points, or nothing proves who it is or that it does solar work.
      </p>
    </>
  );
}

function AiAnswer({ answer }: { answer: NonNullable<Case["withheld"]> }) {
  if ("decision" in answer)
    return (
      <p className="rounded-md bg-muted px-3 py-2 text-sm">
        The AI&apos;s decision: <strong>{label(answer.decision)}</strong>. {label(answer.rule)}. The names are{" "}
        {Math.round(Number(answer.name_similarity))}% alike.
      </p>
    );
  return (
    <div className="space-y-2 rounded-md bg-muted px-3 py-2 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        The AI&apos;s score: <strong className="tabular-nums">{answer.score}</strong> <StatusBadge status={answer.status} />
      </p>
      <ul className="space-y-0.5 text-muted-foreground">
        {answer.breakdown.map((line) => (
          <li key={line.dimension}>
            {DIMENSIONS[line.dimension] ?? line.dimension}: {line.points} of {line.maximum}. {line.reason}
          </li>
        ))}
      </ul>
    </div>
  );
}

const RESULT = { true: "Counts as correct", false: "Counts as incorrect", null: "Not counted" } as const;

function Given({ item }: { item: Case }) {
  const result = item.result!;
  const answers = result.answers;
  return (
    <p className="text-sm text-muted-foreground">
      <span className="font-medium text-foreground">{RESULT[String(result.passed) as keyof typeof RESULT]}.</span>{" "}
      {answers?.category === "trust_scoring" && `Answer: ${answers.score} points, ${label(answers.status).toLowerCase()}. `}
      {answers?.category === "deduplication" &&
        `Answer: ${answers.same_business ? "the same business" : "two businesses"}. `}
      Assessed by {result.assessed_by}, {formatDateTime(result.assessed_at)}.{result.notes && ` “${result.notes}”`}
    </p>
  );
}
