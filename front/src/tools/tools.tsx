import React from "react";
import { useNavigate } from "react-router-dom";
import { Settings, Telescope, MapPin, CameraIcon, Focus, MapIcon, Cable, Compass, Crosshair } from "lucide-react";
import { useTranslation } from 'react-i18next';
import { H1 } from '../../design-system/text/titles';

const ToolsDashboard: React.FC = () => {
  const navigate = useNavigate();
  const { t } = useTranslation();
  const cards = [
     {
      title: t('config.focus'),
      description: t('config.focusDesc'),
      icon: <Focus className="h-6 w-6" />,
      route: "/tools/focus",
    },
    {
      title: t('config.goto'),
      description: t('config.gotoDesc'),
      icon: <Crosshair className="h-6 w-6" />,
      route: "/tools/goto",
    },
    {
      title: t('config.polar'),
      description: t('config.polarDesc'),
      icon: <Compass className="h-6 w-6" />,
      route: "/tools/polar",
    },
    {
      title: t('config.dark'),
      description: t('config.darkDesc'),
      icon: <CameraIcon className="h-6 w-6" />,
      route: "/tools/dark",
    },
     {
      title: t('config.map'),
      description: t('config.mapDesc'),
      icon: <MapIcon className="h-6 w-6" />,
      route: "/tools/map",
    },
    {
      title: t('config.telescopeConfig'),
      description: t('config.telescopeConfigDesc'),
      icon: <Telescope className="h-6 w-6" />,
      route: "/tools/telescopes",
    },
    {
      title: t('config.observatoryConfig'),
      description: t('config.observatoryConfigDesc'),
      icon: <MapPin className="h-6 w-6" />,
      route: "/tools/observatories",
    },
    {
      title: t('config.driverConfig'),
      description: t('config.driverConfigDesc'),
      icon: <Cable className="h-6 w-6" />,
      route: "/tools/driver",
    },
    {
      title: t('config.generalConfig'),
      description: t('config.generalConfigDesc'),
      icon: <Settings className="h-6 w-6" />,
      route: "/tools/config",
    }
  ];

  return (
    <div className="mx-auto w-full max-w-5xl py-4">
      <H1>{t('config.tools')}</H1>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {cards.map((card) => (
          <button
            key={card.route}
            type="button"
            onClick={() => navigate(card.route)}
            className="group flex items-start gap-4 rounded-xl border border-white/10 bg-slate-900/60 p-5 text-left transition-colors hover:border-sky-400/50 hover:bg-slate-800/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
          >
            <span className="rounded-lg bg-sky-500/10 p-2.5 text-sky-400 transition-colors group-hover:bg-sky-500/20">{card.icon}</span>
            <span className="min-w-0">
              <span className="block font-semibold text-white">{card.title}</span>
              <span className="mt-1 block text-sm text-slate-400">{card.description}</span>
            </span>
          </button>
        ))}
      </div>
    </div>
  );
};

export default ToolsDashboard; 