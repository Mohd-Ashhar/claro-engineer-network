"use client";

import { useQuery } from "@tanstack/react-query";
import { api, type Schemas } from "@/lib/api/client";

export function useMe() {
  return useQuery({ queryKey: ["me"], queryFn: () => api<Schemas["Me"]>("/me"), staleTime: 60_000 });
}

/** For showing or hiding controls. The API enforces the same rules. */
export function usePermissions() {
  const role = useMe().data?.role;
  return {
    canOperate: role === "admin" || role === "operations_manager",
    canReview: role === "admin" || role === "reviewer",
    isAdmin: role === "admin",
  };
}
