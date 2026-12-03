import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../styles/app.css";
import { initMode } from "../lib/theme";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { Methods } from "./Methods";

initMode();
createRoot(document.getElementById("root")!).render(<StrictMode><ErrorBoundary where="methods page"><Methods /></ErrorBoundary></StrictMode>);
