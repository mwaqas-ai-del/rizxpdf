import { mutation, query } from "./_generated/server";
import { v } from "convex/values";
import { requireServiceSecret } from "./auth";

const SLUG = "rizxpdf";

export const get = query({
  args: {
    serviceSecret: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    return await ctx.db
      .query("serviceConfig")
      .withIndex("by_slug", (q) => q.eq("slug", SLUG))
      .unique();
  },
});

export const upsert = mutation({
  args: {
    serviceSecret: v.string(),
    maxPdfMb: v.number(),
    requestTimeoutSeconds: v.number(),
    rateLimitPerMinute: v.number(),
    maxConcurrentJobs: v.number(),
    enableOcr: v.boolean(),
    updatedAt: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const existing = await ctx.db
      .query("serviceConfig")
      .withIndex("by_slug", (q) => q.eq("slug", SLUG))
      .unique();
    const { serviceSecret, ...config } = args;
    const payload = { slug: SLUG, ...config };
    if (existing === null) {
      await ctx.db.insert("serviceConfig", payload);
    } else {
      await ctx.db.patch(existing._id, payload);
    }
    return { ok: true };
  },
});
