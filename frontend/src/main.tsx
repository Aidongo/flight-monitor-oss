import { createRoot } from "react-dom/client";
import App, { AppBoundary } from "./App";
import "./index.css";
const root = document.getElementById("root");
if (!root) throw new Error("页面入口缺失");
createRoot(root).render(
  <AppBoundary>
    <App />
  </AppBoundary>,
);
