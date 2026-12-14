import { readFile, writeFile } from "node:fs/promises";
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
    {
      name: "inline-homepage-styles",
      hooks: {
        async "astro:build:done"({ dir }) {
          const index = new URL("index.html", dir);
          let html = await readFile(index, "utf8");

          // Put the responsive LCP hint ahead of the stylesheet bytes.
          const preload = html.match(/<link rel="preload" as="image"[^>]+imagesrcset="[^"]*moskvasiti[^"]*"[^>]*>/)?.[0];
          if (preload) {
            html = html.replace(preload, "").replace("</title>", "</title>" + preload);
          }

          // Inline only on the entry page to avoid blocking round-trips on a cold load.
          const stylesheets = [...html.matchAll(/<link rel="stylesheet" href="\/assets\/([\w.-]+\.css)">/g)];
          for (const [tag, filename] of stylesheets) {
            const css = await readFile(new URL("assets/" + filename, dir), "utf8");
            html = html.replace(tag, () => "<style>" + css.replace(/<\/style/gi, "<\\/style") + "</style>");
          }
          await writeFile(index, html);
        },
      },
    },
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
          chunkFileNames: "assets/[name]-[hash].js",
          entryFileNames: "assets/[name]-[hash].js",
        },
      },
    },
  },
});
