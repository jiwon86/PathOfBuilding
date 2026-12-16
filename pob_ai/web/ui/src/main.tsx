import React, { useEffect } from "react";
import ReactDOM from "react-dom/client";
import { App } from "./App";
import { dismissBootMask } from "./bootMask";
import { AppErrorBoundary } from "./components/AppErrorBoundary";
import { GrantedSkillTooltipProvider } from "./components/GrantedSkillTooltipContext";
import { PoeKeywordProvider } from "./components/PoeKeywords";
import { GameI18nProvider } from "./gameI18n";
import { I18nProvider } from "./i18n";
import { installVitePreloadRecovery, markHealthyAppBoot } from "./lazyWithRecovery";
import "./styles.css";
import "./mobile-shell.css";
import "./mobile-tabs.css";

installVitePreloadRecovery();

// 첫 React 커밋 직후 초기 HTML 부팅 마스크(#pob-boot-mask)를 부드럽게 해제한다.
const BootMaskHost: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  useEffect(() => {
    const raf = window.requestAnimationFrame(() => {
      dismissBootMask(false);
    });
    markHealthyAppBoot();
    return () => window.cancelAnimationFrame(raf);
  }, []);
  return <>{children}</>;
};

try {
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <AppErrorBoundary>
        <I18nProvider>
          <GameI18nProvider>
            <PoeKeywordProvider>
              <GrantedSkillTooltipProvider>
                <BootMaskHost>
                  <App />
                </BootMaskHost>
              </GrantedSkillTooltipProvider>
            </PoeKeywordProvider>
          </GameI18nProvider>
        </I18nProvider>
      </AppErrorBoundary>
    </React.StrictMode>,
  );
} catch (err) {
  dismissBootMask(true);
  throw err;
}
