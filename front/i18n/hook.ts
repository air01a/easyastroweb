// hooks/useLanguage.ts
import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';

type SupportedLanguage = 'en' | 'fr' ;

const STORAGE_KEY = 'language'; // absent : langue du navigateur

const supportedLanguages: SupportedLanguage[] = ['en', 'fr'];

const isLanguageSupported = (lang: string): lang is SupportedLanguage => {
  return supportedLanguages.includes(lang as SupportedLanguage);
};

export const useLanguage = () => {
  const { i18n } = useTranslation();
  
  const storeLanguage = localStorage.getItem(STORAGE_KEY);
  
  // Fonction pour changer la langue
  const changeLanguage = (language: string | null): void => {
    if (language === null) {
      localStorage.removeItem(STORAGE_KEY);
      // Mode auto-detect : détecter depuis le navigateur
      const browserLang = navigator.language.split('-')[0];
      const detectedLang = isLanguageSupported(browserLang) ? browserLang : 'en';
      
      i18n.changeLanguage(detectedLang);
    } else {
      // Langue fixée manuellement
      if (isLanguageSupported(language)) {
        localStorage.setItem(STORAGE_KEY, language);
        i18n.changeLanguage(language);
      } else {
        console.warn(`Langue non supportée: ${language}`);
      }
    }
  };
  
  // Appliquer la langue choisie, ou celle du navigateur
  useEffect(() => {
    if (storeLanguage === null || !isLanguageSupported(storeLanguage)) {
      // Mode auto-detect
      const browserLang = navigator.language.split('-')[0];
      const detectedLang = isLanguageSupported(browserLang) ? browserLang : 'en';
      
      if (i18n.language !== detectedLang) {
        i18n.changeLanguage(detectedLang);
      }
    } else {
      // Langue fixée
      if (i18n.language !== storeLanguage) {
        i18n.changeLanguage(storeLanguage);
      }
    }
  }, [storeLanguage, i18n]);
  
  return {
    currentLanguage: i18n.language as SupportedLanguage,
    isAutoDetect: storeLanguage === null,
    changeLanguage,
    supportedLanguages,
  };
};