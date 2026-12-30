import { Fragment } from "react";

const PARTS = /(\{link\}|\*[^*\n]+\*)/;

/** A message as WhatsApp shows it: *stars* make words bold, and {link} is the registration link. */
export function MessageText({ children, link }: { children: string; link?: string }) {
  return (
    <p className="break-words whitespace-pre-line">
      {children.split(PARTS).map((part, index) => (
        <Fragment key={index}>
          {part === "{link}" ? (
            <span lang="en" className="rounded-md bg-accent px-1.5 py-0.5 text-xs font-medium break-all text-accent-foreground">
              {link ?? "registration link"}
            </span>
          ) : PARTS.test(part) ? (
            <strong className="font-semibold">{part.slice(1, -1)}</strong>
          ) : (
            part
          )}
        </Fragment>
      ))}
    </p>
  );
}
