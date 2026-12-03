import { resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // 本机完整职责路由当前在 8001；标准口 8000 若被旧进程占坑，勿改回默认 8000
      "/api": process.env.VITE_DEV_PROXY_TARGET || "http://127.0.0.1:8001",
    },
  },
  build: {
    rollupOptions: {
      input: {
        main: resolve(__dirname, "index.html"),
        duty: resolve(__dirname, "duty.html"),
      },
    },
  },
});
