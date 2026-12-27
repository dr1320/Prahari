/**
 * Hindi (हिन्दी) message catalogue.
 *
 * Follows the same partial-coverage convention as the base catalogue:
 * `settings.*` is left untranslated so the English fallback path is exercised
 * on a real surface and reported accurately in the language switcher.
 */

import type { Messages } from './en';

type Translation<T> = { [K in keyof T]?: T[K] extends string ? string : Translation<T[K]> };

export const hi: Translation<Messages> = {
  common: {
    save: 'सहेजें',
    cancel: 'रद्द करें',
    retry: 'पुनः प्रयास करें',
    loading: 'लोड हो रहा है…',
    search: 'खोजें',
    close: 'बंद करें',
    unknown: 'अज्ञात',
    notMeasured: 'मापा नहीं गया',
  },

  nav: {
    alerts: 'अलर्ट',
    cases: 'केस',
    hunt: 'हंट',
    explore: 'एक्सप्लोर',
    settings: 'सेटिंग्स',
  },

  alerts: {
    title: 'अलर्ट',
    empty: 'कोई अलर्ट नहीं',
    emptyHint: 'अभी तक कोई घटना आपके डिटेक्शन से मेल नहीं खाई है। इवेंट स्ट्रीम शुरू करने के लिए सेटिंग्स में डेटा स्रोत जोड़ें।',
    loadFailed: 'अलर्ट लोड नहीं हो सके',
    loadFailedHint: 'कतार पढ़ी नहीं जा सकी, इसलिए यह खाली कतार नहीं है।',
    severity: 'गंभीरता',
    status: 'स्थिति',
    assignee: 'नियुक्त व्यक्ति',
    firstSeen: 'पहली बार देखा गया',
    lastSeen: 'आखिरी बार देखा गया',
    count: '{count} अलर्ट',
    countOne: '1 अलर्ट',
  },

  severity: {
    critical: 'अति गंभीर',
    high: 'उच्च',
    medium: 'मध्यम',
    low: 'निम्न',
    info: 'सूचना',
  },

  cases: {
    title: 'केस',
    empty: 'कोई केस नहीं',
    loadFailed: 'केस लोड नहीं हो सके',
    openedAt: 'खोला गया',
  },

  hunt: {
    title: 'थ्रेट हंटिंग',
    ask: 'सरल भाषा में पूछें',
    run: 'हंट चलाएं',
  },

  language: {
    description: 'कंसोल किस भाषा में दिखे, चुनें। यह इस डिवाइस पर सहेजा जाता है और आपकी प्रोफ़ाइल से सिंक होता है।',
    scopeTitle: 'यह क्या अनुवाद करता है',
    scopeNote: 'केवल नीचे दी गई स्क्रीन अनुवादित हैं। बाकी कंसोल अंग्रेजी में रहेगा चाहे आप कोई भी भाषा चुनें।',
    covered: 'अनुवादित',
    fallback: 'अंग्रेजी में दिखता है',
    absent: 'अनुवादित नहीं',
    coverage: '{total} में से {translated} स्ट्रिंग',
    contribute: 'आपकी भाषा नहीं है? अंग्रेजी के साथ एक नया कैटलॉग जोड़ें।',
  },
};
