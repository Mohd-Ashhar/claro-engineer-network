import { TONES } from "@/components/status-badge";
import { cn } from "@/lib/utils";

/** The bands match the limits used for the verification status. */
export function Score({ value, name }: { value: string | null; name: string }) {
  if (value === null) return <span className="text-muted-foreground">Not scored</span>;
  const score = Number(value);
  const tone = score >= 75 ? TONES.good : score >= 55 ? TONES.info : TONES.neutral;
  return (
    <span
      aria-label={`${name}: ${score} of 100`}
      className={cn("inline-block min-w-10 rounded-md border px-1.5 py-0.5 text-center font-medium tabular-nums", tone)}
    >
      {score}
    </span>
  );
}
