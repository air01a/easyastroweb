import { useMemo, useState } from "react";
import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { AlertTriangle, ChartLine, GripVertical, Plus, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import AltitudeChart from "../../design-system/altitude-graph/altitude-graph";
import type { CatalogItem } from "../../lib/astro/catalog/catalog.type";
import type { ImageConfig } from "./plan.type";
import type { PlanTarget, Slot } from "../../src/plan/plan-schedule";
import { formatDuration, formatHour, LOW_ALTITUDE, targetSeconds } from "../../src/plan/plan-schedule";
import CaptureRow from "./capture-row";
import { targetColor } from "./night-timeline";

export default function TargetCard({ position, target, item, slot, sunset, sunrise, filters, expositions, gains, hasDark, onChange, onAddCapture, onRemove }: {
  position: number; target: PlanTarget; item: CatalogItem; slot: Slot; sunset: number; sunrise: number;
  filters: string[]; expositions: number[]; gains: number[];
  hasDark: (capture: ImageConfig) => boolean;
  onChange: (target: PlanTarget) => void; onAddCapture: () => void; onRemove: () => void;
}) {
  const { t } = useTranslation();
  const [showChart, setShowChart] = useState(false);
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({ id: target.index });
  const planned = slot.end > slot.start;

  const warnings = [
    slot.pastSunrise && t("plan.warnSunrise"),
    slot.minAltitude !== null && slot.minAltitude < LOW_ALTITUDE && t("plan.warnLow", { altitude: slot.minAltitude }),
    slot.masked && t("plan.warnMasked"),
  ].filter(Boolean) as string[];

  // Nouveau tableau à chaque changement : AltitudeChart y ajoute les zones masquées.
  const ranges = useMemo(() => [
    { start: 15, end: sunset, color: "#475569" },
    { start: sunrise, end: 100, color: "#475569" },
    ...(slot.end > slot.start ? [{ start: slot.start, end: slot.end, color: "#34d399" }] : []),
  ], [sunset, sunrise, slot.start, slot.end]);

  const updateCapture = (id: number, change: Partial<ImageConfig>) =>
    onChange({ ...target, captures: target.captures.map((c) => (c.id === id ? { ...c, ...change } : c)) });

  return (
    <article
      id={`target-${target.index}`}
      ref={setNodeRef}
      style={{ transform: CSS.Translate.toString(transform), transition }}
      className={`scroll-mt-20 rounded-xl border border-white/10 bg-slate-900/60 p-4 ${isDragging ? "relative z-10 opacity-70 shadow-2xl" : ""}`}
    >
      <header className="flex items-center gap-3">
        <button ref={setActivatorNodeRef} type="button" {...attributes} {...listeners} aria-label={t("plan.move")} title={t("plan.move")}
          className="-ml-1 cursor-grab touch-none rounded p-1 text-slate-500 hover:text-white active:cursor-grabbing">
          <GripVertical className="h-5 w-5" />
        </button>
        <img src={`/catalog/${item.image}`} alt="" className="h-12 w-12 rounded-full object-cover" />
        <div className="min-w-0 flex-1">
          <h2 className="flex items-center gap-2 font-semibold text-white">
            <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${targetColor(position)}`} />
            <span className="truncate">{item.name}</span>
          </h2>
          <p className="text-sm tabular-nums text-slate-400">
            {planned
              ? `${formatHour(slot.start)} → ${formatHour(slot.end)} · ${formatDuration(targetSeconds(target))}${slot.minAltitude !== null ? ` · ${t("plan.minAltitude", { altitude: slot.minAltitude })}` : ""}`
              : t("plan.empty")}
          </p>
        </div>
        <button type="button" onClick={() => setShowChart(!showChart)} aria-pressed={showChart} aria-label={t("plan.altitude")} title={t("plan.altitude")}
          className={`rounded-lg p-2 transition-colors hover:bg-white/10 ${showChart ? "text-sky-300" : "text-slate-400"}`}>
          <ChartLine className="h-5 w-5" />
        </button>
        <button type="button" onClick={onRemove} aria-label={t("plan.removeTarget")} title={t("plan.removeTarget")}
          className="rounded-lg p-2 text-slate-400 transition-colors hover:bg-rose-500/15 hover:text-rose-300">
          <X className="h-5 w-5" />
        </button>
      </header>

      {warnings.length > 0 && (
        <p className="mt-3 flex items-start gap-2 rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />{warnings.join(" · ")}
        </p>
      )}

      {showChart && <div className="mt-3 h-[220px]"><AltitudeChart sunset={sunset} sunrise={sunrise - 24} data={item.altitudeData || []} selectedRanges={ranges} /></div>}

      <div className="mt-3 space-y-2">
        {target.captures.map((capture) => (
          <CaptureRow key={capture.id} capture={capture} filters={filters} expositions={expositions} gains={gains} hasDark={hasDark(capture)}
            onChange={(change) => updateCapture(capture.id, change)}
            onRemove={() => onChange({ ...target, captures: target.captures.filter((c) => c.id !== capture.id) })} />
        ))}
      </div>

      <footer className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <button type="button" onClick={onAddCapture}
          className="flex items-center gap-1.5 rounded-lg border border-dashed border-white/20 px-3 py-1.5 text-sm text-sky-300 transition-colors hover:border-sky-400 hover:bg-sky-500/10">
          <Plus className="h-4 w-4" />{t("plan.addCapture")}
        </button>
        <label className="flex items-center gap-2 text-sm text-slate-400">
          {t("plan.waitBefore")}
          <input type="number" min={0} step={5} value={Math.round(target.delay / 60) || ""} placeholder="0"
            onChange={(e) => onChange({ ...target, delay: Math.max(0, Number(e.target.value) || 0) * 60 })}
            className="w-20 rounded-lg border border-white/20 bg-slate-800 px-2 py-1.5 text-right text-white focus:border-sky-400 focus:outline-none" />
          min
        </label>
      </footer>
    </article>
  );
}
