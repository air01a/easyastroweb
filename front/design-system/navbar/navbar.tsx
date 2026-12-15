import { useState } from 'react';
import { Menu, Telescope, X } from 'lucide-react';
import { NavButton } from '../navbutton/navbutton';
import LanguageButton from './languageButton';
import NightModeButton from './nightModeButton';
import type { NavBarProps } from './navbar.type';
import { useLocation } from "react-router-dom";

export default function NavBar({menu}:NavBarProps) {
    const [menuOpen, setMenuOpen] = useState(false);
    const page=useLocation().pathname;


    const checkSelection = (href:string, page:string, type:string|undefined):boolean => {
        if (type=='exact') {
        return page==href;
        } else {
        return page.startsWith(href);
        }
    }
    const getMenu = () => {
         return menu.map((item, index) => {
            return (
                <NavButton
                    key={index}
                    href={item.href}
                    selected={checkSelection(item.href, page, item.matcher)}
                    onClick={()=>setMenuOpen(false)}
                >{item.name}</NavButton>
            );
        });
    }

  return (
    <div className="sticky top-0 z-40 flex flex-col bg-slate-950/80 text-white backdrop-blur">
      {/* Navigation */}
      <nav className="border-b border-white/10 px-4 py-2.5 flex items-center justify-between">
        <div className="flex items-center gap-2 text-lg font-bold tracking-tight"><Telescope className="h-5 w-5 text-sky-400" />EasyAstro</div>

        <div className="flex items-center gap-2">
        {/* Desktop Menu */}
        <div className="hidden md:flex gap-1">
          {getMenu()}
        </div>

        <LanguageButton />
        <NightModeButton />

        {/* Mobile Menu Toggle */}
        <button
          className="md:hidden"
          onClick={() => setMenuOpen(!menuOpen)}
          aria-label="Ouvrir le menu"
        >
          {menuOpen ? <X size={24} /> : <Menu size={24} />}
        </button>
        </div>
      </nav>

      {/* Mobile Menu */}
            {menuOpen && (
        <div className="fixed top-0 left-0 w-full h-screen bg-slate-950/95 flex flex-col items-center justify-center z-50">
          <button
            className="absolute top-4 right-4"
            onClick={() => setMenuOpen(false)}
            aria-label="Fermer le menu"
          >
            <X size={32} className="text-white" />
          </button>

          <div className="flex flex-col items-center gap-8 text-2xl">
            {getMenu()}
          </div>
        </div>
      )}
      
    </div>
  );
}
