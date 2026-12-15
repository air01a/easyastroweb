import type { PlanTarget, Slot } from "../../src/plan/plan-schedule";
import { formatHour } from "../../src/plan/plan-schedule";

const COLORS = ["bg-sky-500", "bg-violet-500", "bg-emerald-500", "bg-fuchsia-500", "bg-cyan-500", "bg-indigo-500"];
export const targetColor = (position: number) => COLORS[position % COLORS.length];

/** La nuit, du coucher au lever du soleil, avec un bloc par objet. */
export default function NightTimeline({ targets, slots, names, sunset, sunrise }: {
  targets: PlanTarget[]; slots: Slot[]; names: string[]; sunset: number; sunrise: number;
}) {
  const end = Math.max(sunrise, ...slots.map((s) => s.end));
  const percent = (hour: number) => ((hour - sunset) / (end - sunset)) * 100;
  const hours: number[] = [];
  for (let h = Math.ceil(sunset + 0.5); h < end - 0.5; h += 2) hours.push(h);

  return (
    <div>
      <div className="relative h-10 overflow-hidden rounded-lg bg-slate-800">
        {end > sunrise && <div className="absolute inset-y-0 right-0 bg-rose-500/30" style={{ left: `${percent(sunrise)}%` }} />}
        {slots.map((slot, i) => slot.end > slot.start && (
          <a
            key={targets[i].index}
            href={`#target-${targets[i].index}`}
            title={`${names[i]} ${formatHour(slot.start)} – ${formatHour(slot.end)}`}
            className={`absolute inset-y-1 flex items-center overflow-hidden rounded px-1.5 text-xs font-medium text-white hover:brightness-110 ${targetColor(i)}`}
            style={{ left: `${percent(slot.start)}%`, width: `max(3px, calc(${percent(slot.end) - percent(slot.start)}% - 2px))` }}
          >
            <span className="truncate">{names[i]}</span>
          </a>
        ))}
      </div>
      <div className="relative mt-1 h-4 text-xs text-slate-400">
        <span className="absolute left-0">{formatHour(sunset)}</span>
        {hours.map((h) => percent(h) > 8 && percent(h) < 92 && (
          <span key={h} className="absolute hidden -translate-x-1/2 text-slate-500 sm:inline" style={{ left: `${percent(h)}%` }}>{formatHour(h)}</span>
        ))}
        <span className="absolute right-0">{formatHour(end)}</span>
      </div>
    </div>
  );
}
