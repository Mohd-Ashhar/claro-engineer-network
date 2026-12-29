"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { FormField } from "@/components/form-field";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { api, ApiError, type Schemas } from "@/lib/api/client";
import { type Language, problemText, type Texts } from "./texts";

const MEMBER_TYPES = ["engineer", "contractor", "agency"] as const;

// The messages come from the texts of the chosen language, so they follow when the language is switched.
const schema = z.object({
  full_name: z.string().trim().min(2).max(120),
  display_name: z.string().trim().min(2).max(40),
  business_name: z.string().trim().max(160),
  member_type: z.enum(MEMBER_TYPES),
  district: z.string().min(1),
  years_experience: z.number().int().min(0).max(60),
  solar_experience: z.boolean(),
  services: z.array(z.string()),
  consent: z.literal(true),
});
type Values = z.input<typeof schema>;

export function RegistrationForm({
  token,
  page,
  language,
  t,
  onRegistered,
}: {
  token: string;
  page: Schemas["JoinPage"];
  language: Language;
  t: Texts;
  onRegistered: (registered: Schemas["Registered"]) => void;
}) {
  const queryClient = useQueryClient();
  // The server saves a submission once, so a double tap or a lost answer does not register anyone twice.
  const [submissionId] = useState(() => crypto.randomUUID());
  const { register, handleSubmit, resetField, formState } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      full_name: "",
      display_name: "",
      business_name: "",
      district: page.districts[0],
      solar_experience: false,
      services: [],
    },
  });
  const send = useMutation({
    mutationFn: ({ consent, business_name, ...values }: Values) =>
      api<Schemas["Registered"]>(`/join/${encodeURIComponent(token)}/register`, {
        method: "POST",
        anonymous: true,
        body: {
          ...values,
          business_name: business_name || null,
          state: page.state,
          submission_id: submissionId,
          consent_given: consent,
          consent_version: page.consent_version,
        },
      }),
    onSuccess: (registered) => {
      onRegistered(registered);
      window.scrollTo({ top: 0 });
    },
    onError: (error) => {
      if (!(error instanceof ApiError) || error.code !== "consent_outdated") return;
      resetField("consent");
      void queryClient.invalidateQueries({ queryKey: ["join", token] });
    },
  });
  /** What every field needs: its registration, its state and its message. */
  const field = (name: keyof Texts["errors"]) => ({
    id: name,
    "aria-invalid": !!formState.errors[name],
    "aria-describedby": `${name}-note`,
    ...register(name, name === "years_experience" ? { valueAsNumber: true } : {}),
  });
  const error = (name: keyof Texts["errors"]) => (formState.errors[name] ? t.errors[name] : undefined);
  const place = (name: string) => t.places[name] ?? name;

  return (
    <form onSubmit={handleSubmit((values) => send.mutate(values))} className="space-y-6" noValidate>
      <div>
        <h2 className="text-lg font-semibold">{t.register}</h2>
        <p className="text-sm text-muted-foreground">{t.required}</p>
      </div>
      <FormField id="full_name" label={t.fullName} hint={t.fullNameHint} error={error("full_name")}>
        <Input className="h-11" autoComplete="name" {...field("full_name")} />
      </FormField>
      <FormField id="display_name" label={t.displayName} hint={t.displayNameHint} error={error("display_name")}>
        <Input className="h-11" autoComplete="nickname" {...field("display_name")} />
      </FormField>
      <FormField id="business_name" label={t.businessName} error={error("business_name")}>
        <Input className="h-11" autoComplete="organization" {...field("business_name")} />
      </FormField>
      <FormField id="member_type" label={t.memberType} error={error("member_type")}>
        <NativeSelect className="h-11" defaultValue="" {...field("member_type")}>
          <option value="" disabled>
            {t.choose}
          </option>
          {MEMBER_TYPES.map((type) => (
            <option key={type} value={type}>
              {t.memberTypes[type]}
            </option>
          ))}
        </NativeSelect>
      </FormField>
      <div className="grid grid-cols-2 gap-4">
        <FormField id="district" label={t.district}>
          <NativeSelect id="district" className="h-11" {...register("district")}>
            {page.districts.map((name) => (
              <option key={name} value={name}>
                {place(name)}
              </option>
            ))}
          </NativeSelect>
        </FormField>
        <FormField id="state" label={t.state}>
          <Input id="state" className="h-11" value={place(page.state)} readOnly />
        </FormField>
      </div>
      <FormField id="years_experience" label={t.years} error={error("years_experience")}>
        <Input className="h-11" type="number" inputMode="numeric" min={0} max={60} {...field("years_experience")} />
      </FormField>
      <Choice>
        <input type="checkbox" className={BOX} {...register("solar_experience")} />
        {t.solar}
      </Choice>
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">{t.services}</legend>
        {page.services.map((service) => (
          <Choice key={service.key}>
            <input type="checkbox" value={service.key} className={BOX} {...register("services")} />
            {service.name[language]}
          </Choice>
        ))}
      </fieldset>
      <section className="space-y-3 rounded-lg border bg-card p-4">
        <h2 className="font-medium">{t.privacy}</h2>
        <ul className="list-disc space-y-1.5 pl-5 text-sm text-muted-foreground">
          {page.privacy[language].map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        <div className="space-y-2 border-t pt-3">
          <label className="flex cursor-pointer items-start gap-3 text-sm">
            <input type="checkbox" className={BOX} {...field("consent")} />
            {page.consent[language]}
          </label>
          {formState.errors.consent && (
            <p id="consent-note" className="text-sm text-destructive">
              {t.errors.consent}
            </p>
          )}
        </div>
      </section>
      {send.isError && (
        <Alert variant="destructive">
          <AlertDescription>{problemText(send.error, t)}</AlertDescription>
        </Alert>
      )}
      <Button type="submit" className="h-12 w-full text-base" disabled={send.isPending || send.isSuccess}>
        {send.isPending || send.isSuccess ? t.sending : t.register}
      </Button>
    </form>
  );
}

const BOX = "mt-0.5 size-5 shrink-0 accent-primary outline-none";

function Choice({ children }: { children: React.ReactNode }) {
  return (
    <label className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border bg-card px-3 py-2.5 text-sm has-checked:border-primary has-checked:bg-accent has-focus-visible:ring-3 has-focus-visible:ring-ring/50">
      {children}
    </label>
  );
}
