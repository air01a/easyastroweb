'use client';

import type { CatalogItem } from '../../lib/astro/catalog/catalog.type';
import { CirclePlus, CircleMinus } from 'lucide-react'; // ou une autre lib d’icônes
import { useTranslation } from 'react-i18next';

const statusColors: Record<CatalogItem['status'], string> = {
  'visible': 'bg-emerald-500/15 text-emerald-300',
  'non-visible': 'bg-rose-500/15 text-rose-300',
  'partially-visible': 'bg-amber-500/15 text-amber-300',
  'masked': 'bg-amber-500/15 text-amber-300',
};

export default function AstronomyObjectList({
  objects, onToggle, onClick, 
}: {
  objects: CatalogItem[];
  onToggle: (index: number) => void;
  onClick: (index: number) => void;
}) {
  const { t } = useTranslation();

  return (
    <div className="flex flex-wrap gap-4 items-center justify-center">
      {objects.map((obj, index) => (
        <div
          key={index}
          className={`relative flex-grow min-w-[300px] max-w-sm cursor-pointer rounded-xl border p-4 transition-colors ${obj.isSelected ? "border-sky-400 bg-sky-500/10" : "border-white/10 bg-slate-900/60 hover:border-white/30"}`}
          onClick={() => onClick(index)}
        >
          <div className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${statusColors[obj.status]}`}>
            {t(`catalog.${obj.status.replace('-', ' ')}`)}
          </div>

          <div className="mt-2 flex flex-row items-center gap-4">
            <button
              onClick={(e:React.MouseEvent<HTMLButtonElement>) => { e.stopPropagation(); onToggle(obj.index); }}
              className="absolute top-2 z-150 right-2 text-sky-400"
              aria-label="Sélectionner"
            >
            {obj.isSelected ? <CircleMinus className="text-rose-400" /> : <CirclePlus />}
          </button>
            <img
              src={`/catalog/${obj.image}`}
              alt={obj.name}
              width={120}
              height={120}
              className="rounded-full shadow"
            />
            <div className="flex-1">

              <h2 className="text-xl font-bold">{obj.name}</h2>
              <p className="text-sm text-slate-400">{t(`catalog.${obj.objectType}`)}</p>
              <p className="text-sm">{t('catalog.magnitude')} : {obj.magnitude}</p>
              { obj.illumination && <p className="text-sm">{t('catalog.illumination')} : {obj.illumination}%</p> }
              <p className="text-sm">
                {obj.sunrise
                  ? `${t('catalog.riseSet')} : ${obj.sunrise.toLocaleString().split(' ')[1]} / ${obj.sunset?.toLocaleString().split(' ')[1]}`
                  : 'Circumpolaire'}
              </p>
              <p className="text-sm">{t('global.meridian')}  : {obj.meridian?.toLocaleString().split(' ')[1]}  </p>
              
              <p className="text-sm">{t('global.azimuth')}  : {obj.azimuth?.toFixed(0)}°</p>
              <p className="text-sm">{t('global.altitude')}  :{obj.altitude?.toFixed(0)}°</p>
              <p className="text-sm">{t('catalog.visibleHour')}  : {obj.nbHoursVisible} h</p>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
