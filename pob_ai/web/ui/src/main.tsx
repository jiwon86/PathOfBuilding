import React from "react";
import ReactDOM from "react-dom/client";
import { App } from "./App";
import { AppErrorBoundary } from "./components/AppErrorBoundary";
import { PoeKeywordProvider } from "./components/PoeKeywords";
import { GameI18nProvider } from "./gameI18n";
import { I18nProvider } from "./i18n";
import { installVitePreloadRecovery } from "./lazyWithRecovery";
import "./styles.css";
import "./mobile-shell.css";
import "./mobile-tabs.css";

installVitePreloadRecovery();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AppErrorBoundary>
      <I18nProvider>
        <GameI18nProvider>
          <PoeKeywordProvider>
            <App />
          </PoeKeywordProvider>
        </GameI18nProvider>
      </I18nProvider>
    </AppErrorBoundary>
  </React.StrictMode>,
);
