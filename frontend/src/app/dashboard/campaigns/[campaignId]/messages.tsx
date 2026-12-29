import { Fragment } from "react";
import { CopyButton } from "@/components/copy-button";
import { FormField } from "@/components/form-field";
import { EmptyState } from "@/components/query-state";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import type { Schemas } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { label } from "@/lib/labels";
import type { Language, MessageForm } from "./campaign-form";

type Message = Schemas["CampaignMessage"];
type Edit = (change: Partial<MessageForm>) => void;

const LINK_HINT = "{link} marks the place of the registration link. Use it once.";

/** Once the registration page is open, the texts carry its real address and can be copied. */
export function MessageView({ messages, language, link }: { messages: Message[]; language: Language; link?: string }) {
  const own = messages.filter((m) => m.language === language);
  const first = own.find((m) => m.message_type === "initial_outreach");
  const invitation = own.find((m) => m.message_type === "invitation");
  if (!first && !invitation) return <NotAsked language={language} />;
  return (
    <div className="space-y-4">
      {first && (
        <Letter title="First message" message={first} text={`${first.subject}\n\n${first.message_body}`} link={link}>
          <p className="font-medium">{first.subject}</p>
          <Text link={link}>{first.message_body}</Text>
        </Letter>
      )}
      {invitation && (
        <Letter title="Text on the registration page" message={invitation}>
          <Text>{invitation.message_body}</Text>
        </Letter>
      )}
    </div>
  );
}

export function FollowUpView({ messages, link }: { messages: Message[]; link?: string }) {
  const written = messages.filter((m) => m.follow_up_body);
  if (!written.length) return <EmptyState title="No follow-up is written" />;
  return (
    <div className="space-y-4">
      <p className="text-muted-foreground">For businesses that have not answered the first message.</p>
      {written.map((m) => (
        <Letter key={m.language} title={label(m.language)} message={m} text={m.follow_up_body!} link={link}>
          <Text link={link}>{m.follow_up_body!}</Text>
        </Letter>
      ))}
    </div>
  );
}

function NotAsked({ language }: { language: Language }) {
  return <EmptyState title={`There is no ${label(language)} message`}>The goal did not ask for this language.</EmptyState>;
}

function Letter({
  title,
  message,
  text,
  link,
  children,
}: {
  title: string;
  message: Message;
  /** What a click on "Copy" copies. Only for texts that are sent. */
  text?: string;
  link?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-lg border bg-card">
      <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b px-4 py-3">
        <div>
          <h2 className="text-sm font-medium">{title}</h2>
          <p className="text-xs text-muted-foreground">
            {message.generated_by_ai ? "Written by the AI" : `Changed by a person, ${formatDateTime(message.updated_at)}`}
          </p>
        </div>
        {text && link && <CopyButton text={text.replaceAll("{link}", link)}>Copy with link</CopyButton>}
      </header>
      <div lang={message.language} className="max-w-prose space-y-3 px-4 py-4 leading-relaxed">
        {children}
      </div>
    </section>
  );
}

function Text({ children, link }: { children: string; link?: string }) {
  return (
    <p className="break-words whitespace-pre-line">
      {children.split("{link}").map((part, index) => (
        <Fragment key={index}>
          {index > 0 && (
            <span lang="en" className="rounded-md bg-accent px-1.5 py-0.5 text-xs font-medium break-all text-accent-foreground">
              {link ?? "registration link"}
            </span>
          )}
          {part}
        </Fragment>
      ))}
    </p>
  );
}

export function MessageEditor({ language, value, onChange }: { language: Language; value: MessageForm; onChange: Edit }) {
  return (
    <div className="space-y-5 rounded-lg border bg-card p-4">
      <FormField id={`${language}-subject`} label="Subject">
        <Input
          id={`${language}-subject`}
          lang={language}
          maxLength={300}
          value={value.subject}
          onChange={(e) => onChange({ subject: e.target.value })}
        />
      </FormField>
      <FormField id={`${language}-body`} label="First message" hint={LINK_HINT}>
        <Textarea
          id={`${language}-body`}
          lang={language}
          maxLength={3000}
          rows={10}
          className="leading-relaxed"
          aria-describedby={`${language}-body-note`}
          value={value.body}
          onChange={(e) => onChange({ body: e.target.value })}
        />
      </FormField>
      <FormField id={`${language}-invitation`} label="Text on the registration page">
        <Textarea
          id={`${language}-invitation`}
          lang={language}
          maxLength={3000}
          rows={5}
          className="leading-relaxed"
          value={value.invitation}
          onChange={(e) => onChange({ invitation: e.target.value })}
        />
      </FormField>
    </div>
  );
}

export function FollowUpEditor({
  messages,
  onChange,
}: {
  messages: Record<Language, MessageForm>;
  onChange: (language: Language, followUp: string) => void;
}) {
  return (
    <div className="space-y-5 rounded-lg border bg-card p-4">
      {(["en", "te"] as const).map((language) => (
        <FormField key={language} id={`${language}-follow-up`} label={`Follow-up in ${label(language)}`} hint={LINK_HINT}>
          <Textarea
            id={`${language}-follow-up`}
            lang={language}
            maxLength={3000}
            rows={5}
            className="leading-relaxed"
            aria-describedby={`${language}-follow-up-note`}
            value={messages[language].followUp}
            onChange={(e) => onChange(language, e.target.value)}
          />
        </FormField>
      ))}
    </div>
  );
}
