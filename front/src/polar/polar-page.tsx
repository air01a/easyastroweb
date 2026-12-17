import { useCallback, useEffect, useState } from "react";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Check, Compass, LoaderCircle, TriangleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";
import { apiService } from "../../api/api";
import Card from "../../design-system/box/card";
import Button from "../../design-system/buttons/main";
import Input from "../../design-system/inputs/input";
import ServiceUnavailable from "../../design-system/messages/service-unavailable";
import { H1 } from "../../design-system/text/titles";
import { useObserverStore } from "../../store/store";
import type { PolarStatus } from "../../types/api.type";
import PolarTarget from "./polar-target";

const POLL_MS = 1000;
const ALIGNED = 0.5; // minutes d'arc : en dessous, ne plus demander de tourner la vis
const GOOD = 2;      // minutes d'arc au total

const formatArc = (minutes: number) => {
  const value = Math.abs(minutes);
  return value >= 60 ? `${Math.floor(value / 60)}° ${String(Math.round(value % 60)).padStart(2, "0")}′` : `${value.toFixed(1)}′`;
};

/** Consigne pour une vis : de combien et dans quel sens la tourner. */
function Screw({ label, value, positive, negative, Positive, Negative }: {
  label: string; value: number; positive: string; negative: string; Positive: typeof ArrowUp; Negative: typeof ArrowUp;
}) {
  const { t } = useTranslation();
  const done = Math.abs(value) < ALIGNED;
  const Icon = done ? Check : value > 0 ? Positive : Negative;
  return (
    <div className={`flex items-center gap-4 rounded-xl border p-4 ${done ? "border-emerald-400/40 bg-emerald-500/10" : "border-white/10 bg-slate-800/60"}`}>
      <Icon className={`h-10 w-10 shrink-0 ${done ? "text-emerald-300" : "text-amber-300"}`} />
      <div>
        <p className="text-sm text-slate-400">{label}</p>
        <p className="text-2xl font-semibold tabular-nums text-white">{formatArc(value)}</p>
        <p className="text-sm text-slate-200">{done ? t("polar.ok") : value > 0 ? positive : negative}</p>
      </div>
    </div>
  );
}

export default function PolarPage() {
  const { t } = useTranslation();
  const { isConnected, telescope, observatory } = useObserverStore();
  const [status, setStatus] = useState<PolarStatus | null>(null);
  const [exposure, setExposure] = useState("3");
  const [pending, setPending] = useState(false);
  const [refused, setRefused] = useState(false);

  const refresh = useCallback(() => apiService.getPolarStatus().then(setStatus).catch(() => undefined), []);

  useEffect(() => {
    if (!isConnected) return;
    refresh();
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer);
  }, [isConnected, refresh]);

  if (!isConnected) return <ServiceUnavailable />;

  const run = async (action: () => Promise<PolarStatus>) => {
    setPending(true);
    setRefused(false);
    try {
      setStatus(await action());
    } catch {
      setRefused(true);
    } finally {
      setPending(false);
    }
  };

  const altaz = telescope.altaz === true;
  const seconds = Number(exposure.replace(",", "."));
  const validExposure = seconds >= 0.5 && seconds <= 30;
  const state = status?.state ?? "idle";
  const running = state === "measuring" || state === "adjusting";
  const error = status?.error ?? null;
  const southern = status?.southern === true;
  const latitude = Number(observatory.latitude) || 0;

  return (
    <div className="mx-auto w-full max-w-4xl space-y-5 py-4">
      <H1>{t("polar.title")}</H1>

      {!running && (
        <Card title={t("polar.before")} icon={<Compass className="h-5 w-5 text-sky-400" />}>
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-300">
            <li>{t("polar.before1")}</li>
            <li>{t("polar.before2")}</li>
            <li>{t("polar.before3")}</li>
            <li>{t("polar.before4")}</li>
          </ul>
          <p className="mt-3 text-sm text-amber-300">{t("polar.experimental")}</p>
          {altaz && <p className="mt-3 text-sm text-rose-300">{t("polar.altaz")}</p>}
          <div className="mt-4 flex flex-wrap items-center gap-4">
            <label className="text-sm text-slate-300">
              {t("polar.exposure")}
              <Input type="text" inputMode="decimal" className="w-20" value={exposure} onChange={(e) => setExposure(e.target.value)} />
            </label>
            <Button disabled={pending || altaz || !validExposure} onClick={() => run(() => apiService.startPolar(seconds))}>
              {t("polar.start")}
            </Button>
            {!validExposure && <span className="text-sm text-rose-300">{t("polar.exposureRange")}</span>}
          </div>
        </Card>
      )}

      {refused && <p role="alert" className="rounded-lg bg-rose-500/10 px-4 py-3 text-sm text-rose-200">{t("polar.refused")}</p>}

      {(state === "error" || state === "expired" || state === "stopped") && (
        <p role="status" className={`flex items-center gap-2 rounded-lg px-4 py-3 text-sm ${state === "error" ? "bg-rose-500/10 text-rose-200" : "bg-slate-800/60 text-slate-200"}`}>
          {state === "error" && <TriangleAlert className="h-5 w-5 shrink-0" />}
          {state === "error" ? t(`polar.reasons.${status?.reason}`, t("polar.reasons.unexpected")) : t(`polar.${state}`)}
        </p>
      )}

      {state === "measuring" && (
        <Card title={t("polar.measuring")} icon={<LoaderCircle className="h-5 w-5 animate-spin text-sky-400" />}>
          <p aria-live="polite" className="text-slate-200">{t("polar.step", { step: Math.max(status?.step ?? 1, 1) })}</p>
          <div className="mt-3 flex gap-2">
            {[1, 2, 3].map((n) => <span key={n} className={`h-2 flex-1 rounded ${n <= (status?.step ?? 0) ? "bg-sky-400" : "bg-slate-700"}`} />)}
          </div>
          <p className="mt-3 text-sm text-amber-300">{t("polar.handsOff")}</p>
        </Card>
      )}

      {error && (
        <Card title={state === "adjusting" ? t("polar.adjusting") : t("polar.lastResult")}>
          <div className="grid gap-5 md:grid-cols-2">
            <div className="space-y-3">
              <Screw label={t("polar.altitude")} value={error.alt} positive={t("polar.lower")} negative={t("polar.raise")} Positive={ArrowDown} Negative={ArrowUp} />
              {/* Tourné vers le pôle : dans l'hémisphère sud, l'ouest est à droite. */}
              <Screw label={t("polar.azimuth")} value={error.az} positive={t("polar.west")} negative={t("polar.east")}
                Positive={southern ? ArrowRight : ArrowLeft} Negative={southern ? ArrowLeft : ArrowRight} />
              <p className={`text-sm ${error.total <= GOOD ? "text-emerald-300" : "text-slate-300"}`}>
                {t("polar.total", { total: formatArc(error.total), drift: status?.drift ?? 0 })}
                {error.total <= GOOD && ` ${t("polar.good")}`}
              </p>
              {state === "adjusting" && (
                <p aria-live="polite" className={`text-sm ${status?.unsolved ? "text-amber-300" : "text-slate-400"}`}>
                  {status?.unsolved
                    ? t("polar.unsolved", { count: status.unsolved, age: Math.round(status.age ?? 0) })
                    : t("polar.age", { age: Math.round(status?.age ?? 0) })}
                </p>
              )}
            </div>
            <PolarTarget error={error} latitude={latitude} label={t("polar.targetLabel")} />
          </div>
          {state === "adjusting" && <p className="mt-4 text-sm text-slate-300">{t("polar.adjustHint")}</p>}
        </Card>
      )}

      {running && (
        <div className="flex flex-wrap gap-3">
          {state === "adjusting" && <Button disabled={pending} onClick={() => run(apiService.measurePolar)}>{t("polar.measure")}</Button>}
          <Button className="bg-slate-700 hover:bg-slate-600" disabled={pending} onClick={() => run(apiService.stopPolar)}>{t("polar.stop")}</Button>
        </div>
      )}

      {running && (status?.photos ?? 0) > 0 && (
        <img src={`${apiService.getBaseUrl()}/observation/last_image?t=${status?.photos}`} alt={t("polar.lastPhoto")}
          className="mx-auto max-h-[40vh] rounded-lg border border-white/10" />
      )}
    </div>
  );
}
