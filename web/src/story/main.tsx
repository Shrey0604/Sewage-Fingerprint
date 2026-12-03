import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../styles/app.css";
import { initMode } from "../lib/theme";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { Story } from "./Story";

initMode();
createRoot(document.getElementById("root")!).render(<StrictMode><ErrorBoundary where="story"><Story /></ErrorBoundary></StrictMode>);
