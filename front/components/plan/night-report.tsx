// Bilan de la nuit : étoiles et FWHM de chaque pose, poses rejetées, incidents.
import { useEffect, useMemo, useState } from "react";
import Plot from "react-plotly.js";
import type { Data, Layout } from "plotly.js";
import { Activity, TriangleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";
import { apiService } from "../../api/api";
import Card from "../../design-system/box/card";
import type { NightFrame, NightReport as Report } from "../../types/api.type";

const COLORS = {
  stars: "#fcd34d",
  fwhm: "#38bdf8",
  rejected: "#fb7185",
  grid: "rgba(255,255,255,0.08)",
  axis: "rgba(255,255,255,0.25)",
  text: "#cbd5e1",
};

export default function NightReport({ refreshKey }: { refreshKey: number }) {
  const { t, i18n } = useTranslation();
  const [night, setNight] = useState<Report | null>(null);

  useEffect(() => {
    let current = true;
    apiService.getNight()
      .then((report) => { if (current) setNight(report); })
      .catch((error) => console.error("Erreur lors du chargement du bilan de la nuit :", error));
    return () => { current = false; };
  }, [refreshKey]);

  const frames = useMemo(() => night?.frames ?? [], [night]);
  const measured = frames.some((f) => f.stars !== null);

  if (!night || (!frames.length && !night.incidents.length)) return null;

  const rejected = frames.filter((f) => f.state === "rejected").length;
  const reason = (code: string | null) => (code ? t(`night.reasons.${code}`, { defaultValue: code }) : "");
  const time = (iso: string) => new Date(iso).toLocaleTimeString(i18n.language, { hour: "2-digit", minute: "2-digit" });

  const series = (value: (f: NightFrame) => number | null, name: string, color: string, yaxis: "y" | "y2"): Data => ({
    type: "scatter",
    mode: "lines+markers",
    x: frames.map((f) => f.number),
    y: frames.map(value),
    yaxis,
    name,
    cliponaxis: false, // une pose sans étoile est posée sur l'axe
    line: { color, width: 1.5 },
    marker: {
      size: 7,
      color: frames.map((f) => (f.state === "rejected" ? COLORS.rejected : color)),
      symbol: frames.map((f) => (f.state === "rejected" ? "x" : "circle")),
    },
    text: frames.map((f) => [`${f.target} · ${time(f.time)}`, reason(f.reason)].filter(Boolean).join("<br>")),
    hovertemplate: `%{text}<br>${name} %{y}<extra></extra>`,
  });

  const axis = { gridcolor: COLORS.grid, zeroline: false, linecolor: COLORS.axis, tickfont: { color: COLORS.text, size: 11 } };
  const title = (text: string) => ({ text, font: { color: COLORS.text, size: 12 } });
  const layout: Partial<Layout> = {
    height: 320,
    margin: { l: 56, r: 16, t: 12, b: 44 },
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: { family: "Geist, sans-serif", color: COLORS.text },
    hoverlabel: { bgcolor: "#0f172a", bordercolor: COLORS.axis, font: { color: "#f8fafc" } },
    showlegend: false,
    xaxis: { ...axis, title: title(t("night.frame")), tickformat: ",d", anchor: "y2" },
    yaxis: { ...axis, title: title(t("night.stars")), domain: [0.55, 1], rangemode: "tozero" },
    yaxis2: { ...axis, title: title(t("night.fwhm")), domain: [0, 0.45], rangemode: "tozero" },
  };

  return (
    <Card
      title={t("night.title")}
      icon={<Activity className="h-5 w-5 text-sky-300" />}
      className="w-full"
      action={
        <span className="text-sm tabular-nums text-slate-300">
          {t("night.kept", { count: frames.length - rejected })}
          {rejected > 0 && <span className="text-rose-300"> · {t("night.rejected", { count: rejected })}</span>}
        </span>
      }
    >
      {measured && (
        <Plot
          data={[
            series((f) => f.stars, t("night.stars"), COLORS.stars, "y"),
            series((f) => (f.fwhm === null ? null : Math.round(f.fwhm * 100) / 100), t("night.fwhm"), COLORS.fwhm, "y2"),
          ]}
          layout={layout}
          config={{ displayModeBar: false, responsive: true }}
          style={{ width: "100%", height: 320 }}
          useResizeHandler
        />
      )}
      {night.incidents.length > 0 ? (
        <ul className="mt-3 max-h-60 space-y-1 overflow-y-auto text-sm">
          {[...night.incidents].reverse().map((incident, i) => (
            <li key={night.incidents.length - i} className="flex items-baseline gap-3 rounded bg-white/5 px-3 py-1.5">
              <TriangleAlert className={`h-3.5 w-3.5 shrink-0 self-center ${incident.code === "target_found" ? "text-emerald-300" : "text-amber-300"}`} />
              <span className="tabular-nums text-slate-400">{time(incident.time)}</span>
              <span className="min-w-0 flex-1 text-slate-200">
                {incident.target && <span className="font-medium">{incident.target} : </span>}
                {t(`night.incidents.${incident.code}`, { defaultValue: incident.code })}
                {incident.reason && <span className="text-slate-400"> ({reason(incident.reason)})</span>}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-sm text-slate-400">{t("night.noIncident")}</p>
      )}
    </Card>
  );
}
