// Tauri 2 패시브 가이드 투명 HUD 전용 진입점 (tree_hud 창)

import React from "react";
import ReactDOM from "react-dom/client";
import { PassiveHudApp } from "./PassiveHudApp";
import "./PassiveHudApp.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <PassiveHudApp />
  </React.StrictMode>,
);
