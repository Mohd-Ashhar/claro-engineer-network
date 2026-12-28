"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { FormField } from "@/components/form-field";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { api, type Schemas } from "@/lib/api/client";
import { label } from "@/lib/labels";

const schema = z.object({
  goal: z.string().trim().min(10, "Describe the goal in at least 10 characters.").max(1000),
  target_count: z.number({ error: "Enter a number." }).int().min(1, "Enter at least 1.").max(200, "Enter 200 or fewer."),
  district: z.string().min(1),
  categories: z.array(z.string()),
  languages: z.array(z.string()).min(1, "Choose at least one language."),
});
type Values = z.infer<typeof schema>;

export function GoalForm({ options }: { options: Schemas["GoalOptions"] }) {
  const router = useRouter();
  const { register, handleSubmit, formState } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      goal: "",
      target_count: 20,
      district: options.districts[0],
      categories: [],
      languages: options.languages,
    },
  });
  const { errors } = formState;

  const start = useMutation({
    mutationFn: async (values: Values) => {
      const goal = await api<Schemas["GoalCreated"]>("/goals", {
        method: "POST",
        body: { ...values, state: options.state },
      });
      return api<Schemas["RunStarted"]>(`/goals/${goal.goal_id}/run`, { method: "POST" });
    },
    onSuccess: (run) => router.push(`/dashboard/research/${run.research_run_id}`),
  });

  return (
    <form onSubmit={handleSubmit((values) => start.mutate(values))} className="space-y-6" noValidate>
      {start.isError && (
        <Alert variant="destructive">
          <AlertDescription>{start.error.message}</AlertDescription>
        </Alert>
      )}
      <FormField id="goal" label="Goal" error={errors.goal?.message}>
        <Textarea
          id="goal"
          rows={4}
          placeholder="Find 20 reliable solar installers near Warangal and get them to join us"
          aria-invalid={!!errors.goal}
          aria-describedby="goal-note"
          {...register("goal")}
        />
      </FormField>
      <div className="grid gap-6 sm:grid-cols-3">
        <FormField id="target_count" label="Partners needed" error={errors.target_count?.message}>
          <Input
            id="target_count"
            type="number"
            min={1}
            max={200}
            aria-invalid={!!errors.target_count}
            {...register("target_count", { valueAsNumber: true })}
          />
        </FormField>
        <FormField id="district" label="District" hint="The neighbouring district is searched too.">
          <NativeSelect id="district" {...register("district")}>
            {options.districts.map((d) => (
              <option key={d}>{d}</option>
            ))}
          </NativeSelect>
        </FormField>
        <FormField id="state" label="State">
          <NativeSelect id="state" disabled>
            <option>{options.state}</option>
          </NativeSelect>
        </FormField>
      </div>
      <Choices
        legend="Business types"
        hint="Leave empty to take them from your goal."
        values={options.categories}
        field={register("categories")}
      />
      <Choices
        legend="Campaign languages"
        values={options.languages}
        field={register("languages")}
        error={errors.languages?.message}
      />
      <Button type="submit" size="lg" disabled={start.isPending || start.isSuccess}>
        {start.isPending || start.isSuccess ? "Starting…" : "Start AI research"}
      </Button>
    </form>
  );
}

function Choices({
  legend,
  hint,
  error,
  values,
  field,
}: {
  legend: string;
  hint?: string;
  error?: string;
  values: string[];
  field: ReturnType<ReturnType<typeof useForm<Values>>["register"]>;
}) {
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">{legend}</legend>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      <div className="flex flex-wrap gap-2">
        {values.map((value) => (
          <label
            key={value}
            className="flex cursor-pointer items-center gap-2 rounded-lg border bg-card px-3 py-1.5 text-sm has-checked:border-primary has-checked:bg-accent has-focus-visible:ring-3 has-focus-visible:ring-ring/50"
          >
            <input type="checkbox" value={value} className="size-4 accent-primary outline-none" {...field} />
            {label(value)}
          </label>
        ))}
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
    </fieldset>
  );
}
