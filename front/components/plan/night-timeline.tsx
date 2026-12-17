import { useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import { useTranslation } from "react-i18next";
import type { PlanTarget, Slot } from "../../src/plan/plan-schedule";
import { captureEnd, captureSeconds, formatHour, LOW_ALTITUDE, moveTarget, resizeCapture } from "../../src/plan/plan-schedule";

const COLORS = ["bg-sky-500", "bg-violet-500", "bg-emerald-500", "bg-fuchsia-500", "bg-cyan-500", "bg-indigo-500"];
export const targetColor = (position: number) => COLORS[position % COLORS.length];

/** État au début du geste : tout est recalculé depuis là, donc revenir en arrière annule. */
type Drag = {
  position: number; series: number | null; x: number; moved: boolean;
  hoursPerPixel: number; end: number; targets: PlanTarget[]; slots: Slot[];
};

/** La nuit : un bloc par objet (à glisser), un segment par série (tirer son bord droit change son nombre d'images). */
export default function NightTimeline({ targets, slots, meridians, flipDelay, names, sunset, sunrise, onChange }: {
  targets: PlanTarget[]; slots: Slot[]; names: string[]; sunset: number; sunrise: number;
  /** Heure où chaque objet franchit le méridien (null : pas de retournement), et attente ensuite en minutes. */
  meridians: (number | null)[]; flipDelay: number;
  onChange: (targets: PlanTarget[]) => void;
}) {
  const { t } = useTranslation();
  const bar = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [focused, setFocused] = useState<number | null>(null);

  // Échelle figée pendant le geste, sinon le bloc fuirait sous le pointeur.
  const end = drag?.end ?? Math.max(sunrise, ...slots.map((s) => s.end));
  const percent = (hour: number) => ((hour - sunset) / (end - sunset)) * 100;
  const hours: number[] = [];
  for (let h = Math.ceil(sunset + 0.5); h < end - 0.5; h += 2) hours.push(h);

  const startDrag = (event: PointerEvent<HTMLElement>, position: number, series: number | null) => {
    if (event.button !== 0 || !bar.current) return;
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    setDrag({
      position, series, x: event.clientX, moved: false, end, targets, slots,
      hoursPerPixel: (end - sunset) / bar.current.getBoundingClientRect().width,
    });
  };

  const moveDrag = (event: PointerEvent<HTMLElement>) => {
    if (!drag) return;
    event.stopPropagation();
    const pixels = event.clientX - drag.x;
    if (!drag.moved && Math.abs(pixels) < 3) return;
    if (!drag.moved) setDrag({ ...drag, moved: true });
    const slot = drag.slots[drag.position];
    const shift = pixels * drag.hoursPerPixel;
    onChange(drag.series !== null
      ? resizeCapture(drag.targets, drag.slots, drag.position, drag.series, captureEnd(drag.targets[drag.position], slot, drag.series) + shift)
      : moveTarget(drag.targets, drag.slots, drag.position, slot.start + shift));
  };

  const endDrag = (event: PointerEvent<HTMLElement>) => {
    if (!drag) return;
    event.stopPropagation();
    if (event.type === "pointercancel") onChange(drag.targets);
    else if (!drag.moved) document.getElementById(`target-${targets[drag.position].index}`)?.scrollIntoView({ behavior: "smooth" });
    setDrag(null);
  };

  // Clavier : flèches = 5 minutes, Maj + flèches = une image de la dernière série.
  const onKeyDown = (event: KeyboardEvent, position: number) => {
    const sign = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!sign) return;
    event.preventDefault();
    const { captures } = targets[position];
    onChange(event.shiftKey
      ? resizeCapture(targets, slots, position, captures.length - 1, slots[position].end + (sign * captures[captures.length - 1].exposureTime) / 3600)
      : moveTarget(targets, slots, position, slots[position].start + sign * (5 / 60)));
  };

  const active = drag?.position ?? focused;
  const slot = active !== null ? slots[active] : undefined;
  const meridian = active !== null ? meridians[active] : null;
  const captures = active !== null ? targets[active]?.captures ?? [] : [];
  const resized = drag && drag.series !== null ? captures[drag.series] : undefined;
  const images = resized ? `${resized.filter} : ${resized.imageCount} images` : `${captures.reduce((sum, c) => sum + c.imageCount, 0)} images`;
  const warn = slot && (slot.masked || slot.pastSunrise || (slot.minAltitude !== null && slot.minAltitude < LOW_ALTITUDE));
  const handlers = { onPointerMove: moveDrag, onPointerUp: endDrag, onPointerCancel: endDrag };

  return (
    <div>
      <div ref={bar} className="relative h-12 select-none overflow-hidden rounded-lg bg-slate-800">
        {end > sunrise && <div className="absolute inset-y-0 right-0 bg-rose-500/30" style={{ left: `${percent(sunrise)}%` }} />}
        {slots.map((s, i) => s.end > s.start && (
          <div
            key={targets[i].index}
            role="button"
            tabIndex={0}
            aria-label={`${names[i]} ${formatHour(s.start)} – ${formatHour(s.end)}`}
            onPointerDown={(e) => startDrag(e, i, null)}
            {...handlers}
            onKeyDown={(e) => onKeyDown(e, i)}
            onFocus={() => setFocused(i)}
            onBlur={() => setFocused(null)}
            className={`absolute inset-y-1 flex cursor-grab touch-none overflow-hidden rounded text-xs font-medium text-white outline-none hover:brightness-110 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-white active:cursor-grabbing ${targetColor(i)} ${active === i ? "z-10 brightness-110" : ""}`}
            style={{ left: `${percent(s.start)}%`, width: `max(${14 * targets[i].captures.length}px, calc(${percent(s.end) - percent(s.start)}% - 2px))` }}
          >
            {targets[i].captures.map((capture, series) => (
              <span
                key={capture.id}
                title={`${names[i]} · ${capture.filter} · ${capture.imageCount} × ${capture.exposureTime} s`}
                className={`relative flex min-w-3.5 items-center overflow-hidden ${series % 2 ? "bg-black/25" : ""}`}
                style={{ flex: `${captureSeconds(capture)} 1 0` }}
              >
                <span className="pointer-events-none truncate pl-1.5 pr-2">
                  {series === 0 && names[i]}{targets[i].captures.length > 1 && <span className="font-normal opacity-80"> {capture.filter}</span>}
                </span>
                <span
                  onPointerDown={(e) => startDrag(e, i, series)}
                  {...handlers}
                  className="absolute inset-y-0 right-0 w-1.5 cursor-ew-resize touch-none bg-white/40 hover:bg-white/80"
                />
              </span>
            ))}
          </div>
        ))}
        {meridians.map((hour, i) => hour !== null && (
          <div
            key={targets[i].index}
            className="pointer-events-none absolute inset-y-0 z-20 border-l-2 border-dashed border-amber-300"
            style={{ left: `${percent(hour)}%` }}
          />
        ))}
      </div>
      <div className="relative mt-1 h-4 text-xs text-slate-400">
        <span className="absolute left-0">{formatHour(sunset)}</span>
        {hours.map((h) => percent(h) > 8 && percent(h) < 92 && (
          <span key={h} className="absolute hidden -translate-x-1/2 text-slate-500 sm:inline" style={{ left: `${percent(h)}%` }}>{formatHour(h)}</span>
        ))}
        <span className="absolute right-0">{formatHour(end)}</span>
      </div>
      <p className={`mt-2 min-h-5 text-sm tabular-nums ${warn ? "text-amber-300" : "text-slate-400"}`} aria-live="polite">
        {slot && active !== null && slot.end > slot.start
          ? [
              names[active],
              `${formatHour(slot.start)} → ${formatHour(slot.end)}`,
              images,
              slot.minAltitude !== null && t("plan.minAltitude", { altitude: slot.minAltitude }),
              meridian !== null && t("plan.meridianFlip", { time: formatHour(meridian + flipDelay / 60) }),
              slot.masked && t("plan.warnMasked"),
              slot.pastSunrise && t("plan.warnSunrise"),
            ].filter(Boolean).join(" · ")
          : t("plan.timelineHint")}
      </p>
    </div>
  );
}
