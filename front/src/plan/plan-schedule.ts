import { AltitudeGraphStep } from "../../lib/astro/astro-utils";
import type { AltitudeGraphType } from "../../lib/astro/astro-utils.type";
import type { PlanType, SavedPlan } from "../../types/api.type";
import type { CatalogItem } from "../../lib/astro/catalog/catalog.type";
import type { ImageConfig } from "../../components/plan/plan.type";

/** Un objet du plan : attente avant de commencer (secondes) puis séries d'images. */
export type PlanTarget = { index: number; delay: number; captures: ImageConfig[] };

/** Heures décimales continues : 25.5 = 1 h 30 le lendemain. */
export type Slot = { start: number; end: number; minAltitude: number | null; masked: boolean; pastSunrise: boolean };

export const LOW_ALTITUDE = 20;

export const captureSeconds = (c: ImageConfig) => (c.exposureTime || 0) * (c.imageCount || 0);
export const targetSeconds = (t: PlanTarget) => t.captures.reduce((sum, c) => sum + captureSeconds(c), 0);

const samplesDuring = (data: AltitudeGraphType, start: number, end: number) => {
  const base = data[0].time;
  const at = (hour: number) => Math.min(Math.max((hour - base) / AltitudeGraphStep, 0), data.length - 1);
  return data.slice(Math.floor(at(start)), Math.ceil(at(end)) + 1);
};

/** Créneau de chaque objet, enchaînés à partir de l'heure de départ. */
export function computeSchedule(targets: PlanTarget[], items: Map<number, CatalogItem>, planStart: number, sunrise: number): Slot[] {
  let cursor = planStart;
  return targets.map((target) => {
    const start = cursor + target.delay / 3600;
    const end = start + targetSeconds(target) / 3600;
    cursor = end;
    const data = items.get(target.index)?.altitudeData;
    const samples = data?.length && end > start ? samplesDuring(data, start, end) : [];
    return {
      start,
      end,
      minAltitude: samples.length ? Math.min(...samples.map((s) => s.altitude)) : null,
      masked: samples.some((s) => s.visibility === "masked"),
      pastSunrise: end > start && end > sunrise,
    };
  });
}

/** Conserve l'ordre et les réglages existants ; ajoute les nouveaux objets, retire les désélectionnés. */
export function mergeTargets(previous: PlanTarget[], selected: CatalogItem[]): PlanTarget[] {
  const wanted = new Set(selected.map((item) => item.index));
  const kept = previous.filter((target) => wanted.has(target.index));
  const known = new Set(kept.map((target) => target.index));
  const added = selected
    .filter((item) => !known.has(item.index))
    .sort((a, b) => (a.meridian && b.meridian ? new Date(a.meridian).getTime() - new Date(b.meridian).getTime() : 0))
    .map((item) => ({ index: item.index, delay: 0, captures: [] }));
  return [...kept, ...added];
}

export function buildPlan(targets: PlanTarget[], items: Map<number, CatalogItem>, planStart: number): PlanType[] {
  let start = planStart;
  return targets.flatMap((target) => {
    const item = items.get(target.index);
    start += target.delay / 3600;
    if (!item) return [];
    return target.captures.map((c) => {
      const entry: PlanType = {
        start, expo: c.exposureTime, nExpo: c.imageCount, ra: item.ra, dec: item.dec,
        filter: c.filter, object: item.name, focus: c.focus, gain: c.gain,
      };
      start += captureSeconds(c) / 3600;
      return entry;
    });
  });
}

/** Heure d'horloge vers heure continue de la nuit : le matin compte comme le lendemain. */
export const toNightHour = (hour: number) => (hour < 12 ? hour + 24 : hour);

/** Heure du méridien (continue) si l'objet le franchit pendant son créneau. */
export function meridianCrossing(slot: Slot, item: CatalogItem | undefined): number | null {
  if (!item?.meridian) return null;
  const date = new Date(item.meridian);
  const hour = toNightHour(date.getHours() + date.getMinutes() / 60);
  return hour > slot.start && hour < slot.end ? hour : null;
}

export const formatHour = (hour: number) => {
  const minutes = Math.round(hour * 60) % 1440;
  return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
};

export const formatDuration = (seconds: number) => {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
};

const SNAP = 5 / 60; // accroche aux 5 minutes

/** Répercute un décalage (s) : les suivants gardent leur heure tant que leur attente le permet. */
const absorbShift = (targets: PlanTarget[], position: number, shift: number): PlanTarget[] => {
  let rest = Math.round(shift);
  return targets.map((target, i) => {
    if (i <= position || rest === 0) return target;
    const delay = Math.max(0, target.delay - rest);
    rest -= target.delay - delay;
    return { ...target, delay };
  });
};

/** Fait commencer un objet à l'heure voulue, au plus tôt à la fin du précédent. */
export function moveTarget(targets: PlanTarget[], slots: Slot[], position: number, start: number): PlanTarget[] {
  const earliest = slots[position].start - targets[position].delay / 3600;
  const snapped = Math.round(start / SNAP) * SNAP;
  const delay = start - earliest < SNAP ? 0 : Math.max(0, Math.round((snapped - earliest) * 3600));
  const moved = targets.map((target, i) => (i === position ? { ...target, delay } : target));
  return absorbShift(moved, position, delay - targets[position].delay);
}

/** Ajuste le nombre d'images d'une série pour qu'elle finisse au plus près de l'heure voulue. */
export function resizeCapture(targets: PlanTarget[], slots: Slot[], position: number, series: number, end: number): PlanTarget[] {
  const target = targets[position];
  const capture = target.captures[series];
  if (!capture || !(capture.exposureTime > 0)) return targets;
  const seconds = (end - captureEnd(target, slots[position], series - 1)) * 3600;
  const resized = { ...capture, imageCount: Math.max(1, Math.round(seconds / capture.exposureTime)) };
  const updated = { ...target, captures: target.captures.map((c, i) => (i === series ? resized : c)) };
  return absorbShift(targets.map((t, i) => (i === position ? updated : t)), position, captureSeconds(resized) - captureSeconds(capture));
}

/** Heure de fin d'une série (-1 : début de l'objet). */
export const captureEnd = (target: PlanTarget, slot: Slot, series: number) =>
  slot.start + target.captures.slice(0, series + 1).reduce((sum, c) => sum + captureSeconds(c), 0) / 3600;

export const toSavedPlan = (name: string, start: number | null, targets: PlanTarget[], items: Map<number, CatalogItem>): SavedPlan => ({
  name,
  start,
  targets: targets.map((target) => ({
    name: items.get(target.index)!.name,
    delay: target.delay,
    captures: target.captures.map(({ imageCount, exposureTime, filter, focus, gain }) => ({ imageCount, exposureTime, filter, focus, gain })),
  })),
});

/** Retrouve les objets par leur nom ; signale ceux qui manquent et remplace les filtres absents de la roue. */
export function fromSavedPlan(plan: SavedPlan, catalog: CatalogItem[], filters: string[]) {
  const byName = new Map(catalog.map((item) => [item.name, item.index]));
  const missingTargets: string[] = [];
  const missingFilters = new Set<string>();
  let id = 1;
  const targets = plan.targets.flatMap((target): PlanTarget[] => {
    const index = byName.get(target.name);
    if (index === undefined) {
      missingTargets.push(target.name);
      return [];
    }
    const captures = target.captures.map((capture) => {
      const known = filters.includes(capture.filter);
      if (!known) missingFilters.add(capture.filter);
      return { ...capture, id: id++, filter: known ? capture.filter : filters[0] };
    });
    return [{ index, delay: target.delay, captures }];
  });
  return { targets, missingTargets, missingFilters: [...missingFilters] };
}

/** Même contenu, quel que soit le nom. */
export const samePlan = (a: SavedPlan, b: SavedPlan) => {
  const content = (plan: SavedPlan) => JSON.stringify([
    plan.start,
    plan.targets.map((t) => [t.name, t.delay, t.captures.map((c) => [c.imageCount, c.exposureTime, c.filter, c.focus, c.gain])]),
  ]);
  return content(a) === content(b);
};
