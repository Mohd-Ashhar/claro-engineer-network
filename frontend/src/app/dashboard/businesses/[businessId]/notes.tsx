"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { api, type Schemas } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";

/** What people add after reading the evidence. Notes never change a score. */
export function Notes({ businessId, notes }: { businessId: string; notes: Schemas["Note"][] }) {
  const queryClient = useQueryClient();
  const [text, setText] = useState("");
  const add = useMutation({
    mutationFn: () => api(`/businesses/${businessId}/notes`, { method: "POST", body: { note: text.trim() } }),
    onSuccess: () => {
      setText("");
      return queryClient.invalidateQueries({ queryKey: ["business", businessId] });
    },
  });
  return (
    <section className="space-y-4 rounded-lg border bg-card p-4 text-sm">
      <h2 className="font-medium">Reviewer notes</h2>
      {notes.length > 0 && (
        <ul className="divide-y">
          {notes.map((note) => (
            <li key={note.id} className="py-2">
              <p className="break-words whitespace-pre-line">{note.note}</p>
              <p className="text-xs text-muted-foreground">
                {note.author}, {formatDateTime(note.created_at)}
              </p>
            </li>
          ))}
        </ul>
      )}
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (text.trim()) add.mutate();
        }}
      >
        <FormField
          id="note"
          label="Add a note"
          hint="Do not include phone numbers or email addresses. Notes do not change the scores."
          error={add.isError ? add.error.message : undefined}
        >
          <Textarea
            id="note"
            rows={2}
            maxLength={2000}
            value={text}
            aria-invalid={add.isError}
            aria-describedby="note-note"
            onChange={(event) => setText(event.target.value)}
          />
        </FormField>
        <Button type="submit" size="sm" disabled={add.isPending || !text.trim()}>
          Save note
        </Button>
      </form>
    </section>
  );
}
