import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath } from "node:url";

export default defineConfig({
  base: "/web/",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    proxy: {
      "/api": {
        target: process.env.FLIGHT_MONITOR_API_URL || "http://127.0.0.1:8931",
        changeOrigin: true,
        bypass(req, res) {
          // Development defaults to reading the live service; mutation QA uses an isolated API.
          if (
            res &&
            req.method !== "GET" &&
            req.url?.split("?")[0] !== "/api/trips/validate" &&
            process.env.FLIGHT_MONITOR_ALLOW_MUTATIONS !== "1"
          ) {
            res.writeHead(403, { "Content-Type": "application/json" });
            res.end(
              JSON.stringify({
                error: "开发预览禁止修改正式数据。写入验证请使用隔离测试服务。",
              }),
            );
            return false;
          }
        },
        configure(proxy) {
          proxy.on("proxyReq", (req) =>
            req.setHeader(
              "Origin",
              process.env.FLIGHT_MONITOR_API_URL || "http://127.0.0.1:8931",
            ),
          );
        },
      },
    },
  },
  build: {
    outDir: "../web",
    emptyOutDir: false,
    assetsDir: "",
    rollupOptions: {
      output: {
        codeSplitting: false,
        entryFileNames: "app.js",
        assetFileNames: "style.css",
      },
    },
  },
});
