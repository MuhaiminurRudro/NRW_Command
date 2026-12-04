import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
import { CitizenPage } from "./pages/CitizenPage";
import "./styles.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, staleTime: 2000 } },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      {/* /report is the public citizen form: its own page, without the operator console around it. */}
      {window.location.pathname.startsWith("/report") ? <CitizenPage /> : <App />}
    </QueryClientProvider>
  </React.StrictMode>,
);
