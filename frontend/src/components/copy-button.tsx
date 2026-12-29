"use client";

import { toast } from "sonner";
import { Button } from "@/components/ui/button";

export function CopyButton({ text, children }: { text: string; children: React.ReactNode }) {
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Copied");
    } catch {
      toast.error("The browser did not allow copying. Select the text and copy it yourself.");
    }
  }
  return (
    <Button variant="outline" size="sm" onClick={copy}>
      {children}
    </Button>
  );
}
