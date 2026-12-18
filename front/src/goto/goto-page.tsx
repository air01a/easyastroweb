import { useCallback, useEffect, useMemo, useState } from "react";
import { Crosshair, LoaderCircle, Search, TriangleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Horizon, MakeTime, Observer } from "astronomy-engine";
import { apiService } from "../../api/api";
import Card, { InfoRow } from "../../design-system/box/card";
import Button from "../../design-system/buttons/main";
import Input from "../../design-system/inputs/input";
import ServiceUnavailable from "../../design-system/messages/service-unavailable";
import { H1 } from "../../design-system/text/titles";
import { formatDec, formatRa, parseDec, parseRa } from "../../lib/astro/coords";
import { isObjectVisible } from "../../lib/astro/astro-utils";
import { useCatalogStore, useObserverStore } from "../../store/store";
import type { GotoSearchResult, GotoStatus, GotoTarget } from "../../types/api.type";
import JogPad from "./jog-pad";

const POLL_MS = 1000;
const SEARCH_DELAY_MS = 300;
const MAX_CATALOG_RESULTS = 8;
const RUNNING = ["slewing", "solving"];

type Result = GotoSearchResult & { fromCatalog: boolean };

const compact = (text: string) => text.replace(/\s+/g, "").toUpperCase();

const formatOffset = (degrees: number) =>
  degrees >= 1 ? `${degrees.toFixed(2)}°` : degrees * 60 >= 1 ? `${(degrees * 60).toFixed(1)}′` : `${Math.round(degrees * 3600)}″`;

export default function GotoPage() {
  const { t } = useTranslation();
  const { isConnected, observatory, telescope } = useObserverStore();
  const catalog = useCatalogStore((state) => state.catalog);

  const [tab, setTab] = useState<"search" | "coords">("search");
  const [query, setQuery] = useState("");
  const [remote, setRemote] = useState<GotoSearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [raText, setRaText] = useState("");
  const [decText, setDecText] = useState("");
  const [coordsName, setCoordsName] = useState("");
  const [target, setTarget] = useState<GotoTarget | null>(null);
  const [solve, setSolve] = useState(true);
  const [status, setStatus] = useState<GotoStatus | null>(null);
  const [pending, setPending] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const [now, setNow] = useState(() => new Date());

  const refresh = useCallback(() => apiService.getGotoStatus().then(setStatus).catch(() => undefined), []);

  useEffect(() => {
    if (!isConnected) return;
    refresh();
    const timer = setInterval(() => {
      refresh();
      setNow(new Date());
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [isConnected, refresh]);

  // Recherche OpenNGC côté back, après une courte pause de frappe.
  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) {
      setRemote([]);
      return;
    }
    let cancelled = false;
    setSearching(true);
    const timer = setTimeout(() => {
      apiService.searchGoto(q)
        .then((results) => { if (!cancelled) setRemote(results); })
        .catch(() => { if (!cancelled) setRemote([]); })
        .finally(() => { if (!cancelled) setSearching(false); });
    }, SEARCH_DELAY_MS);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [query]);

  const results: Result[] = useMemo(() => {
    const q = compact(query);
    if (q.length < 2) return [];
    const local = (catalog ?? [])
      .filter((item) => !item.dynamic && (compact(item.name).includes(q) || compact(item.ngc).startsWith(q)))
      .slice(0, MAX_CATALOG_RESULTS)
      .map((item): Result => ({
        id: item.name, name: item.ngc && item.ngc !== item.name ? `${item.name} / ${item.ngc}` : item.name,
        type: item.objectType, ra: item.ra, dec: item.dec, magnitude: item.magnitude || null, size: null, fromCatalog: true,
      }));
    const known = new Set(local.flatMap((r) => r.name.split(" / ").map(compact)));
    const fromServer = remote.filter((r) => !known.has(compact(r.id))).map((r): Result => ({ ...r, fromCatalog: false }));
    return [...local, ...fromServer];
  }, [query, catalog, remote]);

  const ra = parseRa(raText);
  const dec = parseDec(decText);

  const horizon = useMemo(() => {
    if (!target) return null;
    const lat = Number(observatory.latitude);
    const lon = Number(observatory.longitude);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
    const h = Horizon(MakeTime(now), new Observer(lat, lon, Number(observatory.altitude) || 0), target.ra, target.dec, "normal");
    const mask = Array.isArray(observatory.visibility) ? (observatory.visibility as boolean[]) : [];
    return { altitude: h.altitude, azimuth: h.azimuth, visibility: mask.length ? isObjectVisible(h.altitude, h.azimuth, mask) : null };
  }, [target, observatory, now]);

  if (!isConnected) return <ServiceUnavailable />;

  const state = status?.state ?? "idle";
  const running = RUNNING.includes(state);
  const below = horizon !== null && horizon.altitude < 0;

  const run = async (action: () => Promise<GotoStatus>) => {
    setPending(true);
    setRefused(null);
    try {
      setStatus(await action());
    } catch (e) {
      setRefused(String(e).includes("below_horizon") ? t("goto.refusedHorizon") : t("goto.refused"));
    } finally {
      setPending(false);
    }
  };

  const choose = (r: Result) => setTarget({ name: r.name, ra: r.ra, dec: r.dec });

  const tabClass = (active: boolean) =>
    `rounded-lg px-3 py-1.5 text-sm ${active ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"}`;

  return (
    <div className="mx-auto w-full max-w-4xl space-y-5 py-4">
      <H1>{t("goto.title")}</H1>

      <Card title={t("goto.target")} icon={<Search className="h-5 w-5 text-sky-400" />}
        action={
          <div className="flex gap-2">
            <button type="button" className={tabClass(tab === "search")} onClick={() => setTab("search")}>{t("goto.tabSearch")}</button>
            <button type="button" className={tabClass(tab === "coords")} onClick={() => setTab("coords")}>{t("goto.tabCoords")}</button>
          </div>
        }>
        {tab === "search" ? (
          <div className="space-y-3">
            <Input className="!ml-0 w-full" type="search" autoFocus value={query} placeholder={t("goto.searchPlaceholder")}
              aria-label={t("goto.tabSearch")} onChange={(e) => setQuery(e.target.value)} />
            <p className="text-xs text-slate-400">{t("goto.searchHint")}</p>
            {query.trim().length >= 2 && (
              <ul className="max-h-80 divide-y divide-white/5 overflow-y-auto rounded-lg border border-white/10">
                {results.map((r) => (
                  <li key={`${r.fromCatalog ? "c" : "o"}-${r.id}`}>
                    <button type="button" onClick={() => choose(r)}
                      className={`flex w-full items-baseline gap-3 px-3 py-2 text-left text-sm hover:bg-slate-800 ${target?.name === r.name ? "bg-sky-500/10" : ""}`}>
                      <span className="font-medium text-white">{r.name}</span>
                      <span className="text-slate-400">{r.type}</span>
                      {r.magnitude !== null && <span className="text-slate-400">mag {r.magnitude.toFixed(1)}</span>}
                      {r.fromCatalog && <span className="ml-auto rounded bg-emerald-500/10 px-1.5 text-xs text-emerald-300">{t("goto.fromCatalog")}</span>}
                    </button>
                  </li>
                ))}
                {searching && <li className="flex items-center gap-2 px-3 py-2 text-sm text-slate-400"><LoaderCircle className="h-4 w-4 animate-spin" />…</li>}
                {!searching && results.length === 0 && <li className="px-3 py-2 text-sm text-slate-400">{t("goto.noResult")}</li>}
              </ul>
            )}
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm text-slate-300">
              {t("goto.ra")}
              <Input className="!ml-0 mt-1 w-full" value={raText} placeholder={t("goto.raPlaceholder")} onChange={(e) => setRaText(e.target.value)} />
              {raText && ra === null && <span className="mt-1 block text-xs text-rose-300">{t("goto.invalidRa")}</span>}
            </label>
            <label className="text-sm text-slate-300">
              {t("goto.dec")}
              <Input className="!ml-0 mt-1 w-full" value={decText} placeholder={t("goto.decPlaceholder")} onChange={(e) => setDecText(e.target.value)} />
              {decText && dec === null && <span className="mt-1 block text-xs text-rose-300">{t("goto.invalidDec")}</span>}
            </label>
            <label className="text-sm text-slate-300 sm:col-span-2">
              {t("goto.coordsName")}
              <Input className="!ml-0 mt-1 w-full" value={coordsName} onChange={(e) => setCoordsName(e.target.value)} />
            </label>
            <div className="sm:col-span-2">
              <Button disabled={ra === null || dec === null}
                onClick={() => ra !== null && dec !== null && setTarget({ name: coordsName.trim() || t("goto.coordsDefaultName"), ra, dec })}>
                {t("goto.useCoords")}
              </Button>
            </div>
          </div>
        )}
      </Card>

      {target && (
        <Card title={`${t("goto.selected")} : ${target.name}`} icon={<Crosshair className="h-5 w-5 text-sky-400" />}>
          <InfoRow label={t("goto.ra")}>{formatRa(target.ra)}</InfoRow>
          <InfoRow label={t("goto.dec")}>{formatDec(target.dec)}</InfoRow>
          {horizon && (
            <p className="mt-3 text-sm text-slate-300">
              {t("goto.altaz", { alt: horizon.altitude.toFixed(1), az: horizon.azimuth.toFixed(0) })}
            </p>
          )}
          {below && <p role="alert" className="mt-2 text-sm text-rose-300">{t("goto.belowHorizon")}</p>}
          {!below && horizon?.visibility === "masked" && <p className="mt-2 text-sm text-amber-300">{t("goto.masked")}</p>}
          {!below && horizon?.visibility === "partially-visible" && <p className="mt-2 text-sm text-amber-300">{t("goto.low")}</p>}

          <label className="mt-4 flex items-center gap-2 text-sm text-slate-200">
            <input type="checkbox" checked={solve} onChange={(e) => setSolve(e.target.checked)} />
            {t("goto.solve")}
          </label>
          {!solve && <p className="ml-6 text-xs text-slate-400">{t("goto.solveOff")}</p>}

          <div className="mt-4 flex flex-wrap gap-3">
            <Button disabled={pending || running || below} onClick={() => run(() => apiService.startGoto(target, solve))}>
              {t("goto.go")}
            </Button>
            {running && (
              <Button className="bg-slate-700 hover:bg-slate-600" disabled={pending} onClick={() => run(apiService.stopGoto)}>
                {t("goto.stop")}
              </Button>
            )}
          </div>
        </Card>
      )}

      <JogPad disabled={running || pending} altaz={telescope.altaz === true} />

      {refused && <p role="alert" className="rounded-lg bg-rose-500/10 px-4 py-3 text-sm text-rose-200">{refused}</p>}

      {status && state !== "idle" && (
        <Card title={status.target?.name || t("goto.title")}
          icon={running ? <LoaderCircle className="h-5 w-5 animate-spin text-sky-400" /> : state === "done" ? <Crosshair className="h-5 w-5 text-emerald-400" /> : <TriangleAlert className="h-5 w-5 text-amber-400" />}>
          <p aria-live="polite" className={state === "done" ? "text-emerald-300" : state === "failed" || state === "error" ? "text-rose-300" : "text-slate-200"}>
            {t(`goto.states.${state}`)}
            {state === "error" && status.reason && ` ${t(`goto.reasons.${status.reason}`, t("goto.reasons.unexpected"))}`}
          </p>
          {status.solve && status.attempts > 0 && (
            <p className="mt-2 text-sm text-slate-400">
              {t("goto.attempts", { count: status.attempts })}
              {status.error !== null && ` — ${t("goto.error", { error: formatOffset(status.error) })}`}
              {status.error === null && state === "failed" && ` — ${t("goto.unsolved")}`}
            </p>
          )}
          {running && !target && (
            <div className="mt-4">
              <Button className="bg-slate-700 hover:bg-slate-600" disabled={pending} onClick={() => run(apiService.stopGoto)}>{t("goto.stop")}</Button>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
