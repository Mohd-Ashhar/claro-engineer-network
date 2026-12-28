import { Button } from "@/components/ui/button";
import type { PageMeta } from "@/lib/api/client";

export function Pagination({ meta, onPage }: { meta: PageMeta | null; onPage: (page: number) => void }) {
  if (!meta || meta.total <= meta.limit) return null;
  const first = (meta.page - 1) * meta.limit + 1;
  const last = Math.min(meta.page * meta.limit, meta.total);
  return (
    <nav aria-label="Pages" className="flex items-center justify-between gap-3 text-sm">
      <p className="text-muted-foreground tabular-nums">
        {first}–{last} of {meta.total}
      </p>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" disabled={meta.page === 1} onClick={() => onPage(meta.page - 1)}>
          Previous
        </Button>
        <Button variant="outline" size="sm" disabled={last >= meta.total} onClick={() => onPage(meta.page + 1)}>
          Next
        </Button>
      </div>
    </nav>
  );
}
