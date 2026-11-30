import { QueryClient } from "@tanstack/react-query";
import { ApiClient } from "./api";

/** The intranet edition's single workspace: nobody signs in, so it lasts as long as the page. */
export function createWorkspace() {
  const queries = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
  queries.setQueryDefaults(["search-form"], { gcTime: Infinity });
  queries.setQueryDefaults(["graph-workspace"], { gcTime: Infinity });
  const lifetime = new AbortController();
  return { queries, api: new ApiClient(null, lifetime.signal, () => {}, () => {}) };
}
