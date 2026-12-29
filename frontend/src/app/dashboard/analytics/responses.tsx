import { Badge } from "@/components/ui/badge";
import { TONES } from "@/components/status-badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Schemas } from "@/lib/api/client";

type Response = Schemas["Response"];
type Level = NonNullable<Response["confidence"]>;

const CONFIDENCE: Record<Level, { text: string; tone: keyof typeof TONES }> = {
  preliminary: { text: "Small sample, first impression only", tone: "warn" },
  low: { text: "Small sample, low confidence", tone: "warn" },
  moderate: { text: "Moderate confidence", tone: "info" },
};

/** Says how much a figure can carry. Shown wherever a rate or a recommendation is. */
export function ConfidenceBadge({ level }: { level: Level }) {
  return (
    <Badge variant="outline" className={TONES[CONFIDENCE[level].tone]}>
      {CONFIDENCE[level].text}
    </Badge>
  );
}

const percent = (rate: number | null) => (rate === null ? "–" : `${rate}%`);

export function ResponseFigures({ response }: { response: Response }) {
  const figures = [
    ["Testers", response.testers],
    ["Opened", response.opened],
    ["Joined", response.joined],
    ["Ignored", response.ignored],
    ["Joining rate", percent(response.join_rate)],
    ["Registrations", response.registrations],
  ] as const;
  return (
    <section className="space-y-3">
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border bg-border md:grid-cols-3 lg:grid-cols-6">
        {figures.map(([name, value]) => (
          <div key={name} className="bg-card px-4 py-4">
            <dt className="text-xs text-muted-foreground">{name}</dt>
            <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {response.confidence ? (
        <ConfidenceBadge level={response.confidence} />
      ) : (
        <p className="text-sm text-muted-foreground">No tester outcome has been recorded, so there is no joining rate.</p>
      )}
    </section>
  );
}

type Row = { key: string; name: React.ReactNode; response: Response };

export function ResponseTable({ title, rows }: { title: string; rows: Row[] }) {
  return (
    <section className="space-y-3">
      <h2 className="font-medium">{title}</h2>
      <div className="rounded-lg border bg-card">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead className="text-right">Testers</TableHead>
              <TableHead className="text-right">Opened</TableHead>
              <TableHead className="text-right">Joined</TableHead>
              <TableHead className="text-right">Ignored</TableHead>
              <TableHead className="text-right">Joining rate</TableHead>
              <TableHead className="text-right">Registrations</TableHead>
              <TableHead>How sure</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map(({ key, name, response: r }) => (
              <TableRow key={key} className="align-top">
                <TableCell className="min-w-48 space-y-1 whitespace-normal">{name}</TableCell>
                {[r.testers, r.opened, r.joined, r.ignored, percent(r.join_rate), r.registrations].map((value, i) => (
                  <TableCell key={i} className="text-right tabular-nums">
                    {value}
                  </TableCell>
                ))}
                <TableCell>{r.confidence ? <ConfidenceBadge level={r.confidence} /> : "No outcomes yet"}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

export function OfferTable({ offers }: { offers: Schemas["OfferResponse"][] }) {
  return (
    <section className="space-y-3">
      <div>
        <h2 className="font-medium">By offer</h2>
        <p className="text-sm text-muted-foreground">
          A campaign can contain several offers, so its outcomes count for each of them. Only the last column says what a
          tester named.
        </p>
      </div>
      <div className="rounded-lg border bg-card">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Offer</TableHead>
              <TableHead className="text-right">Campaigns</TableHead>
              <TableHead className="text-right">Tests</TableHead>
              <TableHead className="text-right">Joined</TableHead>
              <TableHead className="text-right">Joining rate</TableHead>
              <TableHead className="text-right">Named most important</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {offers.map((o) => (
              <TableRow key={o.offer_type}>
                <TableCell className="font-medium">{o.name}</TableCell>
                {[o.campaigns, o.tests, o.joined, percent(o.join_rate), o.named_most_important].map((value, i) => (
                  <TableCell key={i} className="text-right tabular-nums">
                    {value}
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}
