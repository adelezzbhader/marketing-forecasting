import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The backend runs on port 8000 (see backend/app/main.py).
// During development Vite proxies /api calls there, so the frontend uses
// same-origin URLs in both development and production.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
  },
});
