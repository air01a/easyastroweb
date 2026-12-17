import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import Swal from "sweetalert2";
import { LoaderCircle, Plus, Rocket } from "lucide-react";
import { DndContext, closestCenter, KeyboardSensor, PointerSensor, useSensor, useSensors } from "@dnd-kit/core";
import type { DragEndEvent } from "@dnd-kit/core";
import { arrayMove, SortableContext, sortableKeyboardCoordinates, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { useCatalogStore, useObserverStore } from "../../store/store";
import { dateToNumber } from "../../lib/astro/astro-utils";
import { apiService } from "../../api/api";
import type { DarkLibraryType, SavedPlan } from "../../types/api.type";
import type { ImageConfig } from "../../components/plan/plan.type";
import Button from "../../design-system/buttons/main";
import Card from "../../design-system/box/card";
import DarkInfoPanel from "../../components/dark/dark-warning";
import History from "../../components/history/history";
import NightReport from "../../components/plan/night-report";
import NightTimeline from "../../components/plan/night-timeline";
import SavedPlans from "../../components/plan/saved-plans";
import TargetCard from "../../components/plan/target-card";
import { buildPlan, computeSchedule, formatDuration, formatHour, fromSavedPlan, meridianCrossing, mergeTargets, targetSeconds, toNightHour, toSavedPlan } from "./plan-schedule";
import type { PlanTarget } from "./plan-schedule";

const DRAFT_KEY = "plan-draft"; // brouillon conservé en quittant la page (retour au catalogue)
const START_KEY = "plan-start"; // sessionStorage : ne doit pas resservir la nuit suivante
const DEFAULT_EXPOSURE = 30;

const loadDraft = (): PlanTarget[] => {
  try {
    const draft = JSON.parse(localStorage.getItem(DRAFT_KEY) ?? "[]");
    return Array.isArray(draft) ? draft : [];
  } catch {
    return [];
  }
};

const uniqueSorted = (values: number[]) => Array.from(new Set(values)).sort((a, b) => a - b);

export default function PlanPage({ refresh }: { refresh: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { catalog, setSelected, updateCatalog } = useCatalogStore();
  const { sunRise, sunSet, camera, filterWheel, telescope } = useObserverStore();
  const [targets, setTargets] = useState<PlanTarget[]>(loadDraft);
  // null : automatique (crépuscule, ou maintenant si la nuit a déjà commencé)
  const [chosenStart, setChosenStart] = useState<number | null>(() => {
    const saved = sessionStorage.getItem(START_KEY);
    return saved ? Number(saved) : null;
  });
  const [darks, setDarks] = useState<DarkLibraryType[]>([]);
  const [isSending, setIsSending] = useState(false);

  useEffect(() => {
    apiService.getDarkForCamera(camera.id as string)
      .then(setDarks)
      .catch((error) => console.error("Erreur lors du chargement des darks :", error));
  }, [camera.id]);

  useEffect(() => {
    if (catalog.length) setTargets((previous) => mergeTargets(previous, catalog.filter((item) => item.isSelected)));
  }, [catalog]);

  useEffect(() => {
    localStorage.setItem(DRAFT_KEY, JSON.stringify(targets));
  }, [targets]);

  useEffect(() => {
    if (chosenStart === null) sessionStorage.removeItem(START_KEY);
    else sessionStorage.setItem(START_KEY, String(chosenStart));
  }, [chosenStart]);

  const items = useMemo(() => new Map(catalog.map((item) => [item.index, item])), [catalog]);
  const visible = targets.filter((target) => items.has(target.index));

  const sunset = dateToNumber(sunSet);
  const sunriseHour = dateToNumber(sunRise);
  const sunrise = sunriseHour <= sunset ? sunriseHour + 24 : sunriseHour;
  const now = toNightHour(dateToNumber(new Date()));
  const planStart = chosenStart ?? (now > sunset && now < sunrise ? now : sunset);
  const slots = computeSchedule(visible, items, planStart, sunrise);
  const flips = telescope.meridian_flip === true && telescope.altaz !== true; // mêmes conditions que le back
  const meridians = slots.map((slot, i) => flips ? meridianCrossing(slot, items.get(visible[i].index)) : null);
  const flipDelay = Math.min(Math.max(Number(telescope.meridian_delay ?? 5), 0), 60);

  const defaultGain = Number(camera.default_gain) || 0;
  const expositions = uniqueSorted(darks.map((d) => d.exposition));
  const gains = uniqueSorted([defaultGain, ...darks.map((d) => d.gain)]);
  const wheelFilters = (filterWheel?.filters as string[] | undefined) ?? [];
  const filters = wheelFilters.length ? wheelFilters : ["No Filter"];
  const hasDark = (c: ImageConfig) => darks.some((d) => d.exposition === c.exposureTime && d.gain === c.gain);

  const captures = visible.flatMap((target) => target.captures);
  const invalid = captures.some((c) => !(c.imageCount > 0) || !(c.exposureTime > 0));
  const end = slots.length ? slots[slots.length - 1].end : planStart;
  const overrun = captures.length > 0 && end > sunrise;

  const sensors = useSensors(
    useSensor(PointerSensor),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const updateTargets = (updated: PlanTarget[]) => {
    const byIndex = new Map(updated.map((target) => [target.index, target]));
    setTargets((previous) => previous.map((target) => byIndex.get(target.index) ?? target));
  };
  const updateTarget = (updated: PlanTarget) => updateTargets([updated]);

  // Nouvelle série : copie de la dernière avec le filtre suivant (pratique en LRVB).
  const addCapture = (target: PlanTarget) => {
    const last = target.captures[target.captures.length - 1];
    const id = Math.max(0, ...targets.flatMap((other) => other.captures.map((c) => c.id))) + 1;
    const capture: ImageConfig = last
      ? { ...last, id, focus: false, filter: filters[(filters.indexOf(last.filter) + 1) % filters.length] }
      : { id, imageCount: 10, exposureTime: expositions[0] ?? DEFAULT_EXPOSURE, filter: filters[0], focus: false, gain: defaultGain };
    updateTarget({ ...target, captures: [...target.captures, capture] });
  };

  const handleDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return;
    setTargets((previous) => arrayMove(
      previous,
      previous.findIndex((target) => target.index === active.id),
      previous.findIndex((target) => target.index === over.id),
    ));
  };

  const loadPlan = (plan: SavedPlan) => {
    const { targets: loaded, missingTargets, missingFilters } = fromSavedPlan(plan, catalog, filters);
    const selected = new Set(loaded.map((target) => target.index));
    setTargets(loaded); // avant la sélection : la fusion avec le catalogue garde alors l'ordre du plan
    updateCatalog(catalog.map((item) => ({ ...item, isSelected: selected.has(item.index) })));
    setChosenStart(plan.start);
    const warnings = [
      missingTargets.length > 0 && t("plan.missingTargets", { names: missingTargets.join(", ") }),
      missingFilters.length > 0 && t("plan.missingFilters", { names: missingFilters.join(", "), replacement: filters[0] }),
    ].filter(Boolean);
    if (warnings.length) Swal.fire({ title: t("plan.loadedWithChanges"), text: warnings.join(" "), icon: "warning" });
  };

  const run = async () => {
    if (isSending) return;
    if (overrun) {
      const answer = await Swal.fire({
        title: t("plan.overrunTitle"),
        text: t("plan.overrunText", { end: formatHour(end), sunrise: formatHour(sunrise) }),
        icon: "warning",
        showCancelButton: true,
        confirmButtonText: t("plan.launchAnyway"),
        cancelButtonText: t("plan.cancel"),
      });
      if (!answer.isConfirmed) return;
    }
    setIsSending(true);
    try {
      await apiService.sendPlans(buildPlan(visible, items, planStart));
      refresh();
    } catch (error) {
      console.error("Error sending plan", error);
      Swal.fire({ title: t("plan.sendError"), icon: "error" });
    } finally {
      setIsSending(false);
    }
  };

  return (
    <div className="space-y-4">
      <SavedPlans current={visible.length ? toSavedPlan("", chosenStart, visible, items) : null} invalid={invalid} onLoad={loadPlan} />
      {visible.length === 0 ? (
        <Card className="text-center">
          <p className="mb-4 text-slate-300">{t("plan.noTarget")}</p>
          <Button onClick={() => navigate("/catalog")}>{t("plan.openCatalog")}</Button>
        </Card>
      ) : (
        <>
          <Card title={t("plan.night")} action={
            <div className="flex flex-wrap items-center justify-end gap-2 text-sm text-slate-400">
              <label className="flex items-center gap-2">
                {t("plan.startAt")}
                <input type="time" value={formatHour(planStart)}
                  onChange={(e) => {
                    const [h, m] = e.target.value.split(":").map(Number);
                    setChosenStart(e.target.value ? toNightHour(h + m / 60) : null);
                  }}
                  className="rounded-lg border border-white/20 bg-slate-800 px-2 py-1 text-white [color-scheme:dark] focus:border-sky-400 focus:outline-none" />
              </label>
              <button type="button" className="rounded-lg px-2 py-1 text-sky-300 hover:bg-white/10" onClick={() => setChosenStart(now)}>{t("plan.now")}</button>
              {chosenStart !== null && (
                <button type="button" className="rounded-lg px-2 py-1 text-sky-300 hover:bg-white/10" onClick={() => setChosenStart(null)}>{t("plan.auto")}</button>
              )}
            </div>
          }>
            <NightTimeline targets={visible} slots={slots} meridians={meridians} flipDelay={flipDelay} names={visible.map((target) => items.get(target.index)!.name)} sunset={Math.min(sunset, planStart)} sunrise={sunrise} onChange={updateTargets} />
          </Card>

          <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={handleDragEnd}>
            <SortableContext items={visible.map((target) => target.index)} strategy={verticalListSortingStrategy}>
              <div className="space-y-3">
                {visible.map((target, position) => (
                  <TargetCard
                    key={target.index}
                    position={position}
                    target={target}
                    item={items.get(target.index)!}
                    slot={slots[position]}
                    sunset={sunset}
                    sunrise={sunrise}
                    filters={filters}
                    expositions={expositions}
                    gains={gains}
                    hasDark={hasDark}
                    onChange={updateTarget}
                    onAddCapture={() => addCapture(target)}
                    onRemove={() => setSelected(target.index, false)}
                  />
                ))}
              </div>
            </SortableContext>
          </DndContext>

          <button type="button" onClick={() => navigate("/catalog")}
            className="flex w-full items-center justify-center gap-2 rounded-xl border border-dashed border-white/20 py-3 text-sm text-slate-300 transition-colors hover:border-sky-400 hover:text-sky-300">
            <Plus className="h-4 w-4" />{t("plan.addTarget")}
          </button>

          <div className="sticky bottom-14 z-20 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/10 bg-slate-900/95 px-4 py-3 shadow-2xl backdrop-blur">
            <p className="text-sm tabular-nums">
              {captures.length === 0 ? <span className="text-slate-400">{t("plan.nothingPlanned")}</span> : (
                <>
                  <span className="font-medium text-white">
                    {captures.reduce((sum, c) => sum + c.imageCount, 0)} images · {formatDuration(visible.reduce((sum, target) => sum + targetSeconds(target), 0))}
                  </span>
                  <span className={overrun ? "text-rose-300" : "text-slate-400"}>
                    {" · "}{t("plan.endsAt", { end: formatHour(end) })}{" · "}
                    {t(overrun ? "plan.overrunBy" : "plan.remaining", { duration: formatDuration(Math.abs(sunrise - end) * 3600) })}
                  </span>
                </>
              )}
            </p>
            <Button onClick={run} disabled={isSending || captures.length === 0 || invalid} className="flex items-center gap-2">
              {isSending ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <Rocket className="h-4 w-4" />}
              {isSending ? t("global.running") : t("plan.launch")}
            </Button>
          </div>
        </>
      )}

      <details className="rounded-xl border border-white/10 bg-slate-900/60 px-4 py-3">
        <summary className="cursor-pointer text-sm text-slate-300">{t("dark.library")}</summary>
        <DarkInfoPanel />
      </details>
      <NightReport refreshKey={0} />
      <History refreshKey={0} />
    </div>
  );
}
