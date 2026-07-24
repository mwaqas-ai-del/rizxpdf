import { defineApp } from "convex/server";
import { v } from "convex/values";

const app = defineApp({
  env: {
    RIZXPDF_CONVEX_SERVICE_SECRET: v.string(),
  },
});

export default app;

