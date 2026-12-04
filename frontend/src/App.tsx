import { useEffect } from "react";
import { Layout, NAV } from "./components/Layout";
import { Empty } from "./components/ui";
import { useLiveConnection } from "./lib/live";
import { useSettings } from "./lib/queries";
import { Link, usePath } from "./lib/router";
import { BacktestingPage } from "./pages/Backtesting";
import { HistoryPage } from "./pages/History";
import { LogsPage } from "./pages/Logs";
import { OverviewPage } from "./pages/Overview";
import { SettingsPage } from "./pages/Settings";
import { StrategiesPage } from "./pages/Strategies";
import { TerminalPage } from "./pages/Terminal";

const ROUTES: Record<string, () => React.JSX.Element> = {
  "/": OverviewPage,
  "/terminal": TerminalPage,
  "/strategies": StrategiesPage,
  "/backtesting": BacktestingPage,
  "/history": HistoryPage,
  "/logs": LogsPage,
  "/settings": SettingsPage,
};

const TITLES: Record<string, string> = Object.fromEntries(NAV.map((item) => [item.to, item.label]));

function useThemeSync() {
  const { data } = useSettings();
  const ui = data?.settings.ui;
  useEffect(() => {
    if (!ui) return;
    const root = document.documentElement;
    root.dataset.theme = ui.theme;
    root.dataset.density = ui.density;
    root.dataset.reduceMotion = String(ui.reduce_motion);
    try {
      localStorage.setItem("ptl-theme", ui.theme);
    } catch {
      /* storage unavailable */
    }
  }, [ui]);
}

export function App() {
  useLiveConnection();
  useThemeSync();
  const path = usePath();
  const normalized = path.length > 1 ? path.replace(/\/+$/, "") : path;
  const Page = ROUTES[normalized];

  useEffect(() => {
    document.title = `${TITLES[normalized] ?? "Not found"} · Paper Trading Lab`;
  }, [normalized]);

  return (
    <Layout>
      {Page ? (
        <Page />
      ) : (
        <Empty action={<Link to="/" className="text-ink underline underline-offset-2">Back to overview</Link>}>Page not found.</Empty>
      )}
    </Layout>
  );
}
