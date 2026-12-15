import { useObserverStore } from "../..//store/store"
import {  MapPin, Telescope, X } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useState } from "react";
import { ObservatoryCard } from "../../components/observatory/observatoryCard";
import Button from "../buttons/main";
import { TelescopeSumUpCard } from "../../components/observatory/telescopeSumUpCard";

export default function Footer() {
    const {observatory, telescope, camera, filterWheel}= useObserverStore();
    const [openMenu, setOpenMenu] = useState<"observatory" | "telescope" | null>(null);
    const navigate = useNavigate();
    const toggleMenu = (menu: "observatory" | "telescope") => {
        setOpenMenu(openMenu === menu ? null : menu);

    }
    const telescopeName = telescope.name;
    const observatoryName = observatory.name; 


    return (
<footer className="fixed bottom-0 left-0 w-full z-30 border-t border-white/10 bg-slate-950/95 text-slate-300 py-2.5 px-4 flex gap-4 items-center justify-between">
      {/* Observatoire */}
      <div className="relative">
        <button
          onClick={() => toggleMenu("observatory")}
          className="flex items-center space-x-2 hover:text-white transition-colors"
        >
          <MapPin className="w-5 h-5 text-sky-400" />
          <span className="text-sm">
            <span className="hidden sm:inline">Site : </span><strong className="text-white">{observatoryName || "Aucun"}</strong>
          </span>
        </button>
        {openMenu === "observatory" && (
            <div
              className="
                z-50
                fixed inset-0
                bg-slate-900 border border-white/10 text-slate-100
                p-8
                flex flex-col
                md:absolute md:inset-auto md:bottom-full md:mb-2 md:left-0
                md:rounded-xl md:shadow-2xl md:w-72
              "
            >
              {/* Barre de titre */}
              <div className="flex justify-between items-center mb-4 md:mb-2">
                <h4 className="font-semibold">Détails du site</h4>
                <button onClick={() => setOpenMenu(null)}>
                  <X className="w-10 h-10 md:w-5 md:h-5" />
                </button>
              </div>

              {/* Contenu */}
              <div className="flex flex-col flex-1 justify-center items-center space-y-4 md:justify-start">
                <ObservatoryCard item={observatory}/>
                <Button
                  onClick={() => {
                    navigate("/tools/observatories");
                    setOpenMenu(null);
                  }}
                  className="text-sm"
                >
                  Changer de site
                </Button>
              </div>
            </div>
          )}


      </div>

      {/* Télescope */}
      <div className="relative">
        <button
          onClick={() => toggleMenu("telescope")}
          className="flex items-center space-x-2 hover:text-white transition-colors"
        >
          <Telescope className="w-5 h-5 text-sky-400" />
          <span className="text-sm">
            <span className="hidden sm:inline">Télescope : </span><strong className="text-white">{telescopeName || "Aucun"}</strong>
          </span>
        </button>

        {openMenu === "telescope" && (
            <div
              className="
                z-50
                fixed inset-0
                bg-slate-900 border border-white/10 text-slate-100
                p-4
                flex flex-col
                md:absolute md:inset-auto md:bottom-full md:mb-2 md:right-0
                md:rounded-xl md:shadow-2xl md:w-72
              "
            >
              {/* Barre de titre */}
              <div className="flex justify-between items-center mb-4 md:mb-2">
                <h4 className="font-semibold">Détails du télescope</h4>
                <button onClick={() => setOpenMenu(null)}>
                  <X className="w-10 h-10 md:w-5 md:h-5" />
                </button>
              </div>

              {/* Contenu */}
              <div className="flex flex-col flex-1 justify-center items-center space-y-4 md:justify-start">
                <TelescopeSumUpCard telescope={telescope} camera={camera} filterWheel={filterWheel}/>
                <Button
                  onClick={() => {
                    navigate("/tools/telescopes");
                    setOpenMenu(null);
                  }}
                  className="text-sm"
                >
                  Changer de télescope
                </Button>
              </div>
            </div>
          )}

      </div>
    </footer>
  );
}
