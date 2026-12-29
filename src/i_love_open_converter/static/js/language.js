// A preference must never be a prerequisite for opening or using a tool.
window.ConverterLanguage = (() => {
  const key = "i-love-open-converter-language";
  return {
    read() {
      try {
        return localStorage.getItem(key) === "pt-BR" ? "pt-BR" : "en";
      } catch {
        return "en";
      }
    },
    save(language) {
      try {
        localStorage.setItem(key, language);
      } catch {
        // Keep the language selected on the current page when persistence is denied.
      }
    },
  };
})();
