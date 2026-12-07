"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { t as translate } from "@/lib/i18n";
import type { Language } from "@/lib/types";

interface LanguageContextValue {
  lang: Language;
  setLang: (lang: Language) => void;
  t: (key: string) => string;
}

const LanguageContext = createContext<LanguageContextValue>({
  lang: "en",
  setLang: () => {},
  t: (k) => k,
});

export function LanguageProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<Language>("en");

  useEffect(() => {
    const saved = window.localStorage.getItem("ijambo_lang") as Language | null;
    if (saved === "en" || saved === "rw" || saved === "fr") {
      setLangState(saved);
    }
  }, []);

  const setLang = (next: Language) => {
    setLangState(next);
    window.localStorage.setItem("ijambo_lang", next);
  };

  return (
    <LanguageContext.Provider
      value={{
        lang,
        setLang,
        t: (key) => translate(lang, key),
      }}
    >
      {children}
    </LanguageContext.Provider>
  );
}

export function useLanguage() {
  return useContext(LanguageContext);
}
