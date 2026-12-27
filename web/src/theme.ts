// Light or dark. Until the user picks one, the site follows their device.

const SAVED = "twiggy_theme";
const device = matchMedia("(prefers-color-scheme: dark)");

export type Theme = "light" | "dark";
export const currentTheme = (): Theme =>
  (localStorage.getItem(SAVED) as Theme | null) ?? (device.matches ? "dark" : "light");

/** The colours themselves are in styles.css, under [data-theme="dark"]. */
export const showTheme = () => {
  document.documentElement.dataset.theme = currentTheme();
};

export const pickTheme = (theme: Theme) => {
  localStorage.setItem(SAVED, theme);
  showTheme();
};

device.addEventListener("change", showTheme);
