import { mutation, query } from "./_generated/server";
import { v } from "convex/values";
import { requireServiceSecret } from "./auth";

function publicKey(record: {
  _id: string;
  name: string;
  keyPrefix: string;
  enabled: boolean;
  createdAt: string;
  lastUsedAt: string | null;
  disabledAt: string | null;
  totalCalls?: number;
  successfulCalls?: number;
  failedCalls?: number;
}) {
  return {
    id: record._id,
    name: record.name,
    key_prefix: record.keyPrefix,
    enabled: record.enabled,
    created_at: record.createdAt,
    last_used_at: record.lastUsedAt,
    disabled_at: record.disabledAt,
    total_calls: record.totalCalls ?? 0,
    successful_calls: record.successfulCalls ?? 0,
    failed_calls: record.failedCalls ?? 0,
  };
}

export const list = query({
  args: {
    serviceSecret: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const records = await ctx.db.query("apiKeys").order("desc").take(100);
    return records.map(publicKey);
  },
});

export const create = mutation({
  args: {
    serviceSecret: v.string(),
    name: v.string(),
    keyHash: v.string(),
    keyPrefix: v.string(),
    createdAt: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const existing = await ctx.db
      .query("apiKeys")
      .withIndex("by_key_hash", (q) => q.eq("keyHash", args.keyHash))
      .unique();
    if (existing !== null) {
      throw new Error("API key hash already exists");
    }
    const id = await ctx.db.insert("apiKeys", {
      name: args.name,
      keyHash: args.keyHash,
      keyPrefix: args.keyPrefix,
      enabled: true,
      createdAt: args.createdAt,
      lastUsedAt: null,
      disabledAt: null,
      totalCalls: 0,
      successfulCalls: 0,
      failedCalls: 0,
    });
    const record = await ctx.db.get(id);
    if (record === null) {
      throw new Error("Created API key could not be read back");
    }
    return publicKey(record);
  },
});

export const authenticateByHash = mutation({
  args: {
    serviceSecret: v.string(),
    keyHash: v.string(),
    usedAt: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const record = await ctx.db
      .query("apiKeys")
      .withIndex("by_key_hash", (q) => q.eq("keyHash", args.keyHash))
      .unique();
    if (record === null || !record.enabled) {
      return null;
    }
    await ctx.db.patch(record._id, { lastUsedAt: args.usedAt });
    return publicKey({ ...record, lastUsedAt: args.usedAt });
  },
});

export const setEnabled = mutation({
  args: {
    serviceSecret: v.string(),
    id: v.id("apiKeys"),
    enabled: v.boolean(),
    updatedAt: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    await ctx.db.patch(args.id, {
      enabled: args.enabled,
      disabledAt: args.enabled ? null : args.updatedAt,
    });
    const record = await ctx.db.get(args.id);
    if (record === null) {
      throw new Error("API key was not found");
    }
    return publicKey(record);
  },
});

export const recordUsage = mutation({
  args: {
    serviceSecret: v.string(),
    apiKeyId: v.id("apiKeys"),
    keyPrefix: v.string(),
    eventType: v.union(v.literal("extract"), v.literal("auth_failed")),
    ok: v.boolean(),
    sourceUrl: v.union(v.string(), v.null()),
    pageCount: v.union(v.number(), v.null()),
    imageCount: v.union(v.number(), v.null()),
    characters: v.union(v.number(), v.null()),
    error: v.union(v.string(), v.null()),
    createdAt: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const { serviceSecret, ...usage } = args;
    await ctx.db.insert("usageEvents", usage);
    const key = await ctx.db.get(args.apiKeyId);
    if (key !== null) {
      await ctx.db.patch(args.apiKeyId, {
        totalCalls: (key.totalCalls ?? 0) + 1,
        successfulCalls: (key.successfulCalls ?? 0) + (args.ok ? 1 : 0),
        failedCalls: (key.failedCalls ?? 0) + (args.ok ? 0 : 1),
      });
    }
    return { ok: true };
  },
});

export const recentUsage = query({
  args: {
    serviceSecret: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    return await ctx.db.query("usageEvents").withIndex("by_created_at").order("desc").take(50);
  },
});

export const backfillCallCounts = mutation({
  args: {
    serviceSecret: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const keys = await ctx.db.query("apiKeys").take(100);
    let updated = 0;
    for (const key of keys) {
      const events = await ctx.db
        .query("usageEvents")
        .withIndex("by_api_key_id_and_created_at", (q) => q.eq("apiKeyId", key._id))
        .take(1000);
      const successfulCalls = events.filter((event) => event.ok).length;
      const failedCalls = events.length - successfulCalls;
      await ctx.db.patch(key._id, {
        totalCalls: events.length,
        successfulCalls,
        failedCalls,
      });
      updated += 1;
    }
    return { updated };
  },
});
