import { lazy, Suspense, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import { type ApiClient, type Overview } from "./api";
import { createWorkspace } from "./workspace";
import { OverviewScreen, Shell } from "./Shell";
import { ReaderScreen } from "./Reader";
import { requestSearch, SearchScreen } from "./Search";
import "./fonts.css";
import "./app.css";

const GraphScreen = lazy(() => import("./GraphScreen"));

const EditorScreen = lazy(() => import("./Editor").then(module => ({default: module.EditorScreen})));
const RecentChangesScreen = lazy(() => import("./RecentChanges").then(module => ({default: module.RecentChangesScreen})));
const HealthScreen = lazy(() => import("./Health").then(module => ({default: module.HealthScreen})));

function Home({api}: {api: ApiClient}) {
  const result = useQuery({queryKey: ["overview"], queryFn: ({ signal }) => api.read<Overview>("/api/overview", signal)});
  if (result.isPending) return <p role="status">Loading overview…</p>;
  if (result.isError) return <section><h1>Overview</h1><p role="alert">Overview is unavailable.</p>
    <button onClick={() => void result.refetch()}>Retry</button></section>;
  return <OverviewScreen data={result.data}/>;
}

const routeTitles: Record<string,string> = {"/graph":"Graph", "/search":"Search", "/health":"Health", "/changes":"Recent changes"};

function address() { return location.pathname + location.search + location.hash; }

function App() {
  const [{queries, api}] = useState(createWorkspace);
  const [route, setRoute] = useState(address);
  const [searchRequest, setSearchRequest] = useState(0);
  const url = new URL(route, location.origin);
  const path = url.pathname;

  useEffect(() => {
    const pop = () => setRoute(address());
    window.addEventListener("popstate", pop);
    return () => window.removeEventListener("popstate", pop);
  }, []);

  function navigate(next: string) {
    if (next === route || !next.startsWith("/") || next.startsWith("//")) return;
    history.pushState(null, "", next);
    setRoute(address());
    document.getElementById("workspace-main")?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  // "/login" was the sign-in address; old links still open the overview.
  const home = path === "/" || path === "/login";
  const title = routeTitles[path] ?? "Page unavailable";
  return <QueryClientProvider client={queries}>
    <Shell path={home ? "/" : path} ceiling="restricted" onNavigate={navigate}
      onSearch={query => { requestSearch(queries, query); setSearchRequest(count => count + 1); navigate("/search"); }}>
      {home ? <Home api={api}/> :
        path === "/changes" ? <Suspense fallback={<p role="status">Loading recent changes…</p>}><RecentChangesScreen api={api}/></Suspense> :
        path === "/health" ? <Suspense fallback={<p role="status">Loading health report…</p>}><HealthScreen api={api}/></Suspense> :
        path.startsWith("/editor/") ? <Suspense fallback={<p role="status">Loading editor…</p>}><EditorScreen
          key={path} api={api} id={path.slice("/editor/".length)} history={url.searchParams.get("history") === "true"}/></Suspense> :
        path === "/graph" ? <Suspense fallback={<p role="status">Loading graph…</p>}><GraphScreen api={api} live/></Suspense> :
        path === "/search" ? <SearchScreen key={searchRequest} api={api}/> :
        path.startsWith("/notes/") ? <ReaderScreen api={api} id={path.slice("/notes/".length)}
          history={url.searchParams.get("history") === "true"} section={url.searchParams.get("section")} ownerHistory/>
          : <section className="pending-view"><h1>{title}</h1>
            <p>This page could not be found.</p>
            <a href="/">Back to overview</a></section>}
    </Shell>
  </QueryClientProvider>;
}

createRoot(document.getElementById("root")!).render(<App/>);
