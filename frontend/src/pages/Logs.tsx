import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Button, Checkbox, Chip, Dot, Empty, ErrorBox, Input, Loading, Panel, Select, Table, Td, Th, Tinted, type Tone } from "../components/ui";
import { api } from "../lib/api";
import { simTime, wallClock } from "../lib/format";
import { useLive } from "../lib/live";
import type { LogEntry, LogsResponse, MarketStatus } from "../lib/types";

const LEVELS = ["ERROR", "WARNING", "INFO", "DEBUG"] as const;
const LEVEL_TONE: Record<string, Tone> = { ERROR: "down", CRITICAL: "down", WARNING: "warn", INFO: "neutral", DEBUG: "muted" };
const FEED_TONE: Record<string, Tone> = { ok: "up", degraded: "warn", delayed: "warn", stale: "down", waiting: "muted", ended: "muted" };

export function LogsPage() {
  return (
    <div className="space-y-1">
      <FeedStatus />
      <LogViewer />
    </div>
  );
}

function FeedStatus() {
  const status = useQuery({ queryKey: ["market-status"], queryFn: () => api.get<MarketStatus>("/api/market/status") });
  const data = status.data;
  return (
    <Panel
      title={data ? `Feed · ${data.mode} · ${data.connection}` : "Feed"}
      bodyClass="p-0"
      tools={
        data && (
          <span className="num text-2xs text-ink-3" title="Fault injection settings">
            Faults: missing {data.faults.missing_pct}% · delayed {data.faults.delayed_pct}% · invalid {data.faults.invalid_pct}% · stale after {data.faults.stale_after_bars} bars
          </span>
        )
      }
    >
      <ErrorBox error={status.error} />
      {!data ? (
        <Loading />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Symbol</Th>
              <Th>Status</Th>
              <Th>Last bar (UTC)</Th>
              <Th align="right">Received</Th>
              <Th align="right">Missing</Th>
              <Th align="right">Invalid</Th>
              <Th align="right">Delayed</Th>
              <Th align="right">Discarded</Th>
              <Th>Last issue</Th>
            </tr>
          </thead>
          <tbody>
            {data.symbols.map((s) => (
              <tr key={s.symbol} className="hover:bg-surface-2">
                <Td className="whitespace-nowrap font-medium">{s.symbol}</Td>
                <Td>
                  <span className="inline-flex items-center gap-1.5">
                    <Dot tone={FEED_TONE[s.status] ?? "muted"} />
                    {s.status}
                  </span>
                </Td>
                <Td className="num text-ink-2">{simTime(s.last_bar_ts)}</Td>
                <Td align="right">{s.bars_received.toLocaleString("en-US")}</Td>
                <Td align="right">{s.bars_missing}</Td>
                <Td align="right">{s.bars_invalid}</Td>
                <Td align="right">{s.bars_delayed}</Td>
                <Td align="right">{s.bars_discarded}</Td>
                <Td className="max-w-[24rem] truncate text-ink-2" title={s.last_issue ?? undefined}>
                  {s.last_issue ?? "—"}
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Panel>
  );
}

function LogViewer() {
  const live = useLive();
  const [levels, setLevels] = useState<string[]>(["ERROR", "WARNING", "INFO"]);
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const [follow, setFollow] = useState(true);
  const [older, setOlder] = useState<LogEntry[]>([]);
  const params = { category, search: search.trim() };
  const url = (beforeId?: number) => {
    const sp = new URLSearchParams({ limit: "200" });
    if (params.category) sp.set("category", params.category);
    if (params.search) sp.set("search", params.search);
    if (beforeId) sp.set("before_id", String(beforeId));
    for (const level of levels) sp.append("level", level);
    return `/api/logs?${sp.toString()}`;
  };
  const base = useQuery({
    queryKey: ["logs", levels, category, params.search],
    queryFn: () => api.get<LogsResponse>(url()),
  });

  // Live entries that arrived after the initial load and match the filters.
  const liveRows = useMemo(() => {
    if (!follow) return [];
    const newest = base.data?.logs[0]?.created_at ?? "";
    return live.logs.filter(
      (l) =>
        l.created_at > newest &&
        levels.includes(l.level) &&
        (!category || l.category === category) &&
        (!params.search || l.message.toLowerCase().includes(params.search.toLowerCase())),
    );
  }, [live.logs, base.data, follow, levels, category, params.search]);

  const loadOlder = async () => {
    const all = [...(base.data?.logs ?? []), ...older];
    const last = all[all.length - 1];
    if (!last?.id) return;
    const more = await api.get<LogsResponse>(url(last.id));
    setOlder([...older, ...more.logs]);
  };

  const rows = [...liveRows, ...(base.data?.logs ?? []), ...older];
  const counts = base.data?.counts ?? {};

  return (
    <Panel
      title="Log"
      bodyClass="p-0"
      tools={
        <>
          <div className="flex gap-1" role="group" aria-label="Log levels">
            {LEVELS.map((level) => {
              const on = levels.includes(level);
              return (
                <Chip key={level} on={on} onClick={() => (setOlder([]), setLevels(on ? levels.filter((l) => l !== level) : [...levels, level]))}>
                  {level.toLowerCase()} <span className="num text-ink-3">{counts[level] ?? 0}</span>
                </Chip>
              );
            })}
          </div>
          <Select aria-label="Category" value={category} onChange={(e) => (setOlder([]), setCategory(e.target.value))} className="h-6 w-36 text-xs">
            <option value="">All categories</option>
            {(base.data?.categories ?? []).map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </Select>
          <Input aria-label="Search logs" className="h-6 w-44 text-xs" maxLength={100} placeholder="Search" value={search} onChange={(e) => (setOlder([]), setSearch(e.target.value))} />
          <Checkbox checked={follow} onChange={setFollow} label={<span className="text-xs text-ink-2">Live</span>} />
        </>
      }
    >
      <ErrorBox error={base.error} />
      {base.isLoading ? (
        <Loading />
      ) : rows.length === 0 ? (
        <Empty>No log entries match.</Empty>
      ) : (
        <>
          <div className="max-h-[70vh] overflow-auto">
            <Table>
              <thead>
                <tr>
                  <Th>Time (local)</Th>
                  <Th>Level</Th>
                  <Th>Category</Th>
                  <Th>Message</Th>
                </tr>
              </thead>
              <tbody className="font-mono text-2xs">
                {rows.map((l, i) => (
                  <tr key={l.id ?? `live-${i}-${l.created_at}`} className="hover:bg-surface-2">
                    <Td className="whitespace-nowrap py-1 text-ink-3">{wallClock(l.created_at)}</Td>
                    <Td className="py-1">
                      <Tinted tone={LEVEL_TONE[l.level] ?? "neutral"}>{l.level}</Tinted>
                    </Td>
                    <Td className="py-1 text-ink-2">{l.category}</Td>
                    <Td className="break-words py-1 text-ink">
                      {l.message}
                      {l.context && Object.keys(l.context).length > 0 && <span className="ml-2 text-ink-3">{JSON.stringify(l.context)}</span>}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
          <div className="flex justify-center border-t border-line p-1.5">
            <Button size="sm" variant="ghost" onClick={loadOlder}>
              Load older
            </Button>
          </div>
        </>
      )}
    </Panel>
  );
}
