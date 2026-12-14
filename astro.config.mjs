import { defineConfig } from "astro/config";
import react from "@astrojs/react";
import partytown from "@astrojs/partytown";
import tailwind from "@astrojs/tailwind";
import icon from "astro-icon";
import sitemap from "@astrojs/sitemap";
import { googleAnalyticsMeasurementID, googleTagManagerID } from "./src/config/analytics";

// https://astro.build/config
export default defineConfig({
  site: "https://green-crown.ru/", // Адрес сайта в продакшн-среде
  base: "/", // Для корректной работы относительных путей (особенно при локальной проверке)
  image: { service: { entrypoint: "./src/image-service.mjs" } },
  integrations: [
    tailwind(),
    icon(),
    sitemap({
      filter: (page) => !/^\/(?:zayavka-otpravlena|blog\/tags)(?:\/|$)/.test(new URL(page).pathname),
    }),
    react(),
    ...(googleAnalyticsMeasurementID || googleTagManagerID ? [partytown({
      config: {
        forward: ["dataLayer.push"],
      },
    })] : []),
  ],
  vite: {
    build: {
      rollupOptions: {
        output: {
          assetFileNames: "assets/[name][extname]",
          chunkFileNames: "assets/[name].js",
          entryFileNames: "assets/[name].js",
        },
      },
    },
  },
});
