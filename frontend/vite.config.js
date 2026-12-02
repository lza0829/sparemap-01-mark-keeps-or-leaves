import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 本地开发：/api 代理到本机 12700 的后端（与 docker-compose 的 api 端口一致）
export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:12700",
        changeOrigin: true,
      },
    },
  },
});
